"""Phase 38 acceptance (ROADMAP AM8): the enterprise policy lock, the right-click menu, a full
connect then ``tct uninstall --all``, and the release files that need no network.

* policy: with an administrator's policy in force (an approval floor, ``local_only`` egress, a
  pinned routing, an allowlist of provider hosts), the real client shows what is locked and where
  it comes from, refuses a locked value whole (nothing written), saves a permitted one, refuses a
  provider on a host outside the list, and ``tct`` exits 3 on ``policy_locked``; a policy file a
  user wrote locks nothing;
* Explorer: ``tct install explorer`` writes four verbs under each of the two HKCU roots, a second
  run changes nothing, ``tct uninstall explorer`` removes exactly them;
* connect and disconnect: ``tct setup`` (a provider and its key, a base), then every runtime and
  the menu over the user's own config files, then the MSI's own ``tct uninstall --all
  --keep-data``, or ``--remove-data``: the user's files are byte for byte as before, no telcontar
  key or keyring entry is left, the data folder is kept or gone as asked, the base is untouched;
* release files: the WiX source and the MCPB manifest parse, the version is canonical PEP 440, each
  ``pip-audit`` exception has a reason and a review date that has not passed.

Proven only by the Windows workflows, not here (Linux has no registry, no MSI and no owner SID):
the MSI install, upgrade and uninstall and the real HKCU menu (``packaging/windows/msi_check.ps1``
in ``windows-build.yml``); the menu in a real registry (``tests/install/test_explorer_windows.py``),
the policy values in a real registry and the owner-SID check of the policy file
(``tests/core/test_machine_policy_windows.py``), both in ``ci-windows.yml``.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shlex
import sys
import tomllib
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import pytest
from packaging.version import Version
from typer.testing import CliRunner

from telcontar.agent import providers
from telcontar.cli.main import app
from telcontar.core import machinepolicy, winregistry
from telcontar.core.errors import TctError
from telcontar.core.home import TctHome
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import load_user_config, update_user_config
from telcontar.install.explorer import ACTIONS, ROOTS
from telcontar.install.manage import manifest_path, read_manifest
from telcontar.install.runtimes import RUNTIMES, InstallEnv
from tests.core.test_machine_policy import Write, locked, machine_policy
from tests.install.test_setup import KEY, provider_answers
from tests.install.test_uninstall_all import files
from tests.journeys.conftest import UserEnvironment, tree_state
from tests.support.keyring import InMemoryKeyring
from tests.support.registry import MemoryRegistry
from tests.support.scan import build_tree, open_client

__all__ = ["machine_policy"]

REPO = Path(__file__).resolve().parents[2]
WINDOWS = REPO / "packaging" / "windows"
TCT = "/opt/telcontar/bin/tct"
POLICY = (
    'schema = 1\n[approval]\nmode = "always"\n[egress]\nmode = "local_only"\n'
    '[routing]\nclassify = "local"\n[allow]\nprovider_hosts = ["*.openai.azure.com"]\n'
)
OTHER_MENU = r"Software\Classes\Directory\shell\Other"
MACHINE = ("HKLM", machinepolicy.REGISTRY_KEY)
runner = CliRunner()


@pytest.fixture
def reg() -> MemoryRegistry:
    found = winregistry.make_registry()
    assert isinstance(found, MemoryRegistry)
    return found


# -- the enterprise policy lock ---------------------------------------------------------------------


async def test_the_machine_policy_locks_settings_and_providers(
    machine_policy: Write, tct_home: Path
) -> None:
    home = TctHome(tct_home)
    mine = {"approval": {"mode": "never"}, "egress": {"mode": "allowed"}}
    update_user_config(home, {**mine, "routing": {"classify": "runtime"}})  # before the policy
    path = machine_policy(POLICY)
    async with open_client(tct_home) as client:
        shown = await client.call("settings.get")
        assert shown["locked"] == ["approval.mode", "egress.mode", "routing.classify"]
        assert shown["machine_policy"] == str(path)
        effective = (shown["approval_mode"], shown["egress"]["mode"], shown["routing"]["classify"])
        assert effective == ("always", "local_only", "local")

        before = home.config_file.read_bytes()
        with pytest.raises(TctError) as caught:
            await client.call("settings.save", {"language": "fr", "egress": {"mode": "allowed"}})
        assert locked(caught, "egress.mode")["source"] == str(path)
        assert home.config_file.read_bytes() == before  # all or nothing: not even the language
        asked = {"language": "fr", "routing": {"classify": "local", "summarise": "runtime"}}
        saved = await client.call("settings.save", asked)
        assert saved["language"] == "fr" and saved["locked"] == shown["locked"]

        with pytest.raises(TctError) as caught:
            await client.call(
                "runtime.provider_set",
                {"id": "public", "base_url": "https://api.openai.com/v1", "model": "gpt-5"},
            )
        locked(caught, "allow.provider_hosts")
        listed = await client.call(
            "runtime.provider_set",
            {"id": "corp", "base_url": "https://corp.openai.azure.com/v1", "model": "gpt-5"},
        )
        assert [row["id"] for row in listed["providers"]] == ["corp"]


def test_the_cli_exits_3_on_a_value_the_policy_locks(
    machine_policy: Write, tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine_policy(POLICY)
    monkeypatch.setenv("TCT_TEST_PROVIDER_KEY", KEY)
    out = runner.invoke(app, ["setup", "--answers", str(provider_answers(tmp_path)), "--json"])
    assert out.exit_code == 3, out.output  # its provider is http://127.0.0.1:9/v1
    error = json.loads(out.stdout)["error"]
    assert (error["code"], error["data"]["setting"]) == ("policy_locked", "allow.provider_hosts")
    home = TctHome(tct_home)
    assert not home.config_file.exists() and not manifest_path(home).exists()


@pytest.mark.skipif(sys.platform == "win32" or os.getuid() == 0, reason="POSIX, not as root")
async def test_a_policy_file_a_user_wrote_locks_nothing(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "machine" / "policy.toml"  # owned by this user, as a user could write it
    path.parent.mkdir()
    path.write_text(POLICY, encoding="utf-8")
    monkeypatch.setattr(machinepolicy, "policy_file", lambda: path)
    async with open_client(tct_home) as client:
        shown = await client.call("settings.get")
        assert shown["locked"] == [] and shown["approval_mode"] == "policy"
        assert shown["machine_policy"] == f"ignored: {path} is not owned by an administrator"
        saved = await client.call("settings.save", {"egress": {"mode": "allowed"}})
        assert saved["egress"]["mode"] == "allowed"
        await client.call(
            "runtime.provider_set",
            {"id": "public", "base_url": "https://api.openai.com/v1", "model": "gpt-5"},
        )


# -- the right-click menu ---------------------------------------------------------------------------


def test_the_explorer_menu_round_trip_touches_only_its_own_keys(
    tct_home: Path, reg: MemoryRegistry
) -> None:
    reg.set("HKCU", rf"{OTHER_MENU}\command", "", "other.exe")
    reg.set(*MACHINE, "approval.mode", "always")
    before = {key: dict(values) for key, values in reg.keys.items()}

    out = runner.invoke(app, ["install", "explorer", "--command", TCT, "--json"])
    assert out.exit_code == 0, out.output
    for root in ROOTS:
        verbs = reg.subkeys("HKCU", rf"{root}\shell")
        assert verbs == [f"{n:02d}-{action}" for n, action in enumerate(ACTIONS, 1)]
        for verb in verbs:
            command = reg.get("HKCU", rf"{root}\shell\{verb}\command", "")
            assert isinstance(command, str)
            assert shlex.split(command) == [TCT, "explorer", verb[3:], "%V"]
    written = {key: dict(values) for key, values in reg.keys.items()}
    manifest = manifest_path(TctHome(tct_home)).read_bytes()

    again = runner.invoke(app, ["install", "explorer", "--command", TCT, "--json"])
    assert again.exit_code == 0 and json.loads(again.stdout)["results"][0]["changes"] == []
    assert reg.keys == written and manifest_path(TctHome(tct_home)).read_bytes() == manifest

    gone = runner.invoke(app, ["uninstall", "explorer", "--json"])
    assert gone.exit_code == 0, gone.output
    assert reg.keys == before and "explorer" not in read_manifest(TctHome(tct_home))


# -- connect everything, then uninstall everything --------------------------------------------------


def seed_runtimes(env: InstallEnv) -> None:
    """The user's own config file of each of the six runtimes, and a skill of their own."""
    own = {
        "claude-code": '{"theme": "dark", "mcpServers": {"other": {"command": "x"}}}\n',
        "claude-desktop": '{"mcpServers": {"other": {"command": "x", "args": []}}}\n',
        "opencode": '{\n  "$schema": "https://opencode.ai/config.json",\n  "theme": "tokyo"\n}\n',
        "vscode": '{"servers": {"other": {"type": "stdio", "command": "x"}}}\n',
        "hermes": "model: local\n",
        "vibe": 'active_model = "devstral"\n',
    }
    assert own.keys() == RUNTIMES.keys()
    for runtime_id, text in own.items():
        config = RUNTIMES[runtime_id].config(env)
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(text, encoding="utf-8")
    skill = env.home / ".claude" / "skills" / "mine" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: mine\n---\n", encoding="utf-8")


def msi_uninstall_args() -> list[str]:
    """The arguments the MSI's ``RemoveIntegrations`` action gives ``tct.exe``, silent (UILevel 2)."""
    ns = {"wix": "http://wixtoolset.org/schemas/v4/wxs"}
    root = ET.parse(WINDOWS / "telcontar.wxs").getroot()
    action = root.find(".//wix:CustomAction[@Id='RemoveIntegrations']", ns)
    assert action is not None
    program, *args = shlex.split(action.attrib["ExeCommand"].replace("[UILevel]", "2"))
    assert program == "[INSTALLFOLDER]tct.exe"
    return args


@pytest.mark.parametrize("data", ["--keep-data", "--remove-data"])
def test_everything_connected_then_uninstalled_leaves_no_trace(
    data: str,
    user_environment: UserEnvironment,
    tct_home: Path,
    tmp_path: Path,
    reg: MemoryRegistry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    keyring = InMemoryKeyring({("other-app", "token"): "theirs"})
    monkeypatch.setattr(providers, "make_keystore", lambda: KeyStore(keyring))
    monkeypatch.setenv("TCT_TEST_PROVIDER_KEY", KEY)
    monkeypatch.setenv("COLUMNS", "300")  # a long temporary path stays on one line
    reg.set("HKCU", rf"{OTHER_MENU}\command", "", "other.exe")
    reg.set(*MACHINE, "approval.mode", "always")  # an administrator's: never touched
    registry_before = {key: dict(values) for key, values in reg.keys.items()}
    env, home = InstallEnv.from_os(), TctHome(tct_home)
    seed_runtimes(env)
    base = tmp_path / "base"
    build_tree(base, 3)
    user_files = files(user_environment.home)

    extra = f'language = "fr"\nbase = {json.dumps(str(base))}\nprofile = "generic"'
    setup = runner.invoke(app, ["setup", "--answers", str(provider_answers(tmp_path, extra))])
    assert setup.exit_code == 0, setup.output
    out = runner.invoke(app, ["install", *RUNTIMES, "explorer", "--command", TCT, "--json"])
    assert out.exit_code == 0, out.output
    assert set(read_manifest(home)) == {*RUNTIMES, "explorer", "setup"}
    assert keyring.entries.keys() == {
        ("other-app", "token"),
        ("telcontar.provider.fake", "api_key"),
    }
    assert files(user_environment.home) != user_files and reg.keys != registry_before
    base_before = tree_state(base)
    assert base_before and ".tct" in base_before

    args = msi_uninstall_args()
    assert args == ["uninstall", "--all", "--keep-data", "--ui-level", "2"]
    if data == "--remove-data":
        args[2] = data
    gone = runner.invoke(app, args)
    assert gone.exit_code == 0, gone.output

    assert files(user_environment.home) == user_files
    assert reg.keys == registry_before
    assert not [key for key in reg.keys if "telcontar" in key[1].casefold() and key[0] == "HKCU"]
    assert keyring.entries == {("other-app", "token"): "theirs"}
    assert tree_state(base) == base_before  # the documents and the base's .tct/
    assert f"delete {base.resolve() / '.tct'} by hand" in " ".join(gone.output.split())
    if data == "--keep-data":
        assert home.kbs_dir.is_dir() and read_manifest(home) == {}
        assert load_user_config(home).language is None  # setup's own changes are taken back
    else:
        assert not home.root.exists()


# -- the release files ------------------------------------------------------------------------------


def test_the_windows_package_sources_parse() -> None:
    ns = {"wix": "http://wixtoolset.org/schemas/v4/wxs"}
    package = ET.parse(WINDOWS / "telcontar.wxs").getroot().find("wix:Package", ns)
    assert package is not None and package.attrib["Scope"] == "perUser"  # no admin
    assert package.attrib["Version"] == "$(var.Version)"  # from version.py at build time
    actions = {
        a.attrib["Id"]: a.attrib["ExeCommand"]
        for a in ET.parse(WINDOWS / "telcontar.wxs").getroot().iterfind(".//wix:CustomAction", ns)
    }
    assert actions["StopDaemon"] == '"[INSTALLFOLDER]tct.exe" daemon --stop-all'
    assert actions["OpenApp"] == '"[INSTALLFOLDER]tct.exe" app'
    manifest = json.loads((WINDOWS / "mcpb" / "manifest.json").read_text(encoding="utf-8"))
    server = manifest["server"]
    assert server["type"] == "binary" and server["mcp_config"]["args"] == ["mcp"]
    assert server["mcp_config"]["command"] == "${__dirname}/" + server["entry_point"]
    for name in ("entry.py", "smoke_test.py", "version.py", "telcontar.spec"):
        ast.parse((WINDOWS / name).read_text(encoding="utf-8"), name)
    assert (WINDOWS / "msi_check.ps1").is_file()


def test_the_project_version_is_canonical_pep_440() -> None:
    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    current = pyproject["project"]["version"]
    assert str(Version(current)) == current  # version.py accepting it: tests/packaging


def test_each_audit_exception_has_a_reason_and_a_review_date_not_passed() -> None:
    # A failure here means a review is due: fix the dependency, or review and move the date.
    text = (REPO / ".github" / "pip-audit-exceptions.txt").read_text(encoding="utf-8")
    line_format = re.compile(r"([A-Za-z0-9-]+) +# (.+); review by (\d{4}-\d{2}-\d{2})")
    ids = []
    for line in text.splitlines():
        if not re.match(r"[A-Za-z0-9-]+", line):  # what ci.yml's grep skips
            continue
        found = line_format.fullmatch(line)
        assert found, line
        ids.append(found[1])
        assert date.fromisoformat(found[3]) >= date.today(), line
    assert ids and len(ids) == len(set(ids))
