"""``tct uninstall --all`` (AM7): every target in order, one result each, in a fake home with an
in-memory registry and keyring; the data dir only when confirmed, and never a home, a base or the
1.x folder; a real daemon is stopped in a short home of its own."""

from __future__ import annotations

import asyncio
import json
import shutil
import socket
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from telcontar.agent import providers
from telcontar.cli.commands import plan as plan_cli
from telcontar.cli.main import app
from telcontar.core import winregistry
from telcontar.core.home import TctHome
from telcontar.core.ids import new_ulid
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import load_user_config, update_user_config
from telcontar.daemon.client import DaemonClient
from telcontar.daemon.endpoint import Endpoint
from telcontar.daemon.spawn import pid_alive
from telcontar.install import explorer, uninstall as uninstall_mod
from telcontar.install.manage import install, read_manifest
from telcontar.install.runtimes import RUNTIMES, InstallEnv
from telcontar.install.uninstall import DATA_ENTRIES, uninstall_all
from tests.daemon.conftest import kill_daemon, wait_until
from tests.support.keyring import FailingKeyring, InMemoryKeyring
from tests.support.registry import MemoryRegistry

TCT = "/opt/telcontar/bin/tct"
MINE = ("telcontar.provider.mine", "api_key")
LEGACY = ("telcontar", "llm_api_key")
POLICY = r"Software\Policies\telcontar"
ORDER = ["daemon", *RUNTIMES, "setup", "explorer", "keyring", "socket", "data", "bases"]
runner = CliRunner()


class RecordingRegistry(MemoryRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.writes: list[tuple[str, str]] = []

    def set(self, hive, path, name, value) -> None:  # noqa: ANN001
        self.writes.append((hive, path))
        super().set(hive, path, name, value)

    def delete_tree(self, hive, path) -> None:  # noqa: ANN001
        self.writes.append((hive, path))
        super().delete_tree(hive, path)


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    fake = tmp_path / "fakehome"
    fake.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(fake))
    monkeypatch.setenv("APPDATA", str(fake / "AppData"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake / ".config"))
    return fake


@pytest.fixture
def env(fake_home: Path) -> InstallEnv:
    return InstallEnv.from_os()


@pytest.fixture
def home(tct_home: Path) -> TctHome:
    return TctHome(tct_home)


@pytest.fixture
def reg(monkeypatch: pytest.MonkeyPatch) -> RecordingRegistry:
    fake = RecordingRegistry()
    monkeypatch.setattr(winregistry, "make_registry", lambda: fake)
    fake.set("HKLM", POLICY, "approval.mode", "always")  # an administrator's machine policy
    fake.writes.clear()
    return fake


@pytest.fixture
def keyring(monkeypatch: pytest.MonkeyPatch) -> InMemoryKeyring:
    backend = InMemoryKeyring({LEGACY: "sk-1x-key", MINE: "sk-test-not-a-real-key"})
    monkeypatch.setattr(providers, "make_keystore", lambda: KeyStore(backend))
    return backend


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Whether a person is at a terminal (default: no)."""
    state = [False]
    monkeypatch.setattr(plan_cli, "interactive", lambda: state[0])
    return state


def files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def seed(fake: Path) -> None:
    """Config files of the user's own (two runtimes and the 1.x folder)."""
    (fake / ".claude.json").write_text('{"theme": "dark", "mcpServers": {}}\n', encoding="utf-8")
    (fake / ".hermes").mkdir()
    (fake / ".hermes" / "config.yaml").write_text("model: local\n", encoding="utf-8")
    (fake / ".telcontar").mkdir()
    (fake / ".telcontar" / "settings.toml").write_text("llm = 1\n", encoding="utf-8")


def populate(home: TctHome, env: InstallEnv, base: Path) -> None:
    """Every runtime and the menu installed, a provider with its key, a base with its ``.tct``."""
    for runtime_id in RUNTIMES:
        install(runtime_id, home, env, command=TCT)
    explorer.install(home, command=TCT)
    update_user_config(
        home, {"providers": {"mine": {"base_url": "https://llm.test", "model": "m"}}}
    )
    (base / ".tct").mkdir(parents=True)
    (base / "report.docx").write_bytes(b"the user's document")
    kb = home.kbs_dir / new_ulid()
    kb.mkdir(parents=True)
    (kb / "kb.json").write_text(json.dumps({"roots": [str(base)]}), encoding="utf-8")


def test_everything_goes_in_order_and_the_runtime_configs_end_byte_identical(
    home: TctHome,
    env: InstallEnv,
    fake_home: Path,
    tmp_path: Path,
    reg: RecordingRegistry,
    keyring: InMemoryKeyring,
) -> None:
    seed(fake_home)
    before = files(fake_home)
    base = tmp_path / "base"
    populate(home, env, base)
    assert files(fake_home) != before and reg.keys.keys() - {("HKLM", POLICY)}

    results = uninstall_all(home, env, remove_data=False)
    assert [r.runtime for r in results] == ORDER
    shown = {r.runtime: r for r in results}
    assert files(fake_home) == before
    assert set(reg.keys) == {("HKLM", POLICY)}  # the menu is gone, the policy stays
    assert all(hive == "HKCU" for hive, _ in reg.writes)
    assert MINE not in keyring.entries and keyring.entries[LEGACY] == "sk-1x-key"
    assert shown["keyring"].changes == ["remove the key of provider mine from the OS keyring"]
    assert read_manifest(home) == {}
    assert shown["daemon"].notes == ["no daemon was running"]
    assert "kept" in shown["data"].notes[0] and home.config_file.is_file()  # no terminal: kept
    assert shown["bases"].notes == [f"{base}: delete {base / '.tct'} by hand to remove its state"]
    assert (base / ".tct").is_dir() and (
        base / "report.docx"
    ).read_bytes() == b"the user's document"


def test_the_cli_keeps_the_data_without_a_terminal_and_removes_it_when_asked(
    home: TctHome,
    env: InstallEnv,
    fake_home: Path,
    tmp_path: Path,
    reg: RecordingRegistry,
    keyring: InMemoryKeyring,
    terminal: list[bool],
) -> None:
    seed(fake_home)
    populate(home, env, tmp_path / "base")
    kept = runner.invoke(app, ["uninstall", "--all", "--json"])
    assert kept.exit_code == 0, kept.output
    assert [r["runtime"] for r in json.loads(kept.stdout)["results"]] == ORDER
    assert home.config_file.is_file()

    terminal[0] = True
    asked = runner.invoke(app, ["uninstall", "--all"], input="\n")  # the default is "keep"
    assert "Also remove the data folder" in asked.output and home.config_file.is_file()
    assert "claude-code" not in asked.output  # nothing recorded any more: no runtime result
    confirmed = runner.invoke(app, ["uninstall", "--all"], input="y\n")
    assert confirmed.exit_code == 0, confirmed.output
    assert not home.root.exists()
    assert (fake_home / ".telcontar" / "settings.toml").is_file()  # the 1.x folder stays

    terminal[0] = False
    home.root.mkdir()
    (home.root / "kbs").mkdir()
    gone = runner.invoke(app, ["uninstall", "--all", "--remove-data", "--json"])
    assert gone.exit_code == 0 and not home.root.exists()
    twice = runner.invoke(app, ["uninstall", "--all", "--remove-data", "--json"])
    assert twice.exit_code == 0 and "is gone already" in twice.output  # G5: it crashed


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--all", "claude-code"],
        ["--all", "--keep-data", "--remove-data"],
        ["vscode", "--keep-data"],
    ],
)
def test_the_cli_refuses_a_mixed_or_empty_request(args: list[str]) -> None:
    assert runner.invoke(app, ["uninstall", *args]).exit_code == 2


def test_a_document_in_the_data_folder_stays(home: TctHome, env: InstallEnv) -> None:
    for name in DATA_ENTRIES:
        (home.root / name).mkdir(parents=True)
    (home.root / "notes.txt").write_text("mine", encoding="utf-8")
    data = uninstall_all(home, env, remove_data=True)[-2]
    assert [p.name for p in home.root.iterdir()] == ["notes.txt"]
    assert data.notes == [f"{home.root} stays: telcontar did not write notes.txt"]


@pytest.mark.parametrize("where", ["home", "ancestor", "base", "legacy"])
def test_the_data_is_refused_in_a_home_its_parent_a_base_or_the_1x_folder(
    where: str, env: InstallEnv, fake_home: Path
) -> None:
    root = {
        "home": fake_home,
        "ancestor": fake_home.parent,
        "base": fake_home / "base",
        "legacy": fake_home / ".telcontar",
    }[where]
    (root / ".tct" if where == "base" else root).mkdir(parents=True, exist_ok=True)
    (root / "config.toml").write_text("language = 'en'\n", encoding="utf-8")
    (root / "models").mkdir()
    data = uninstall_all(TctHome(root), env, remove_data=True)[-2]
    assert "was not removed" in data.notes[0] and not data.changes
    assert (root / "config.toml").is_file() and (root / "models").is_dir()


def test_a_failed_target_keeps_the_data_for_a_second_run(
    home: TctHome, env: InstallEnv, reg: RecordingRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    explorer.install(home, command=TCT)
    monkeypatch.setattr(winregistry, "make_registry", lambda: None)  # no registry here
    results = {r.runtime: r for r in uninstall_all(home, env, remove_data=True)}
    assert results["explorer"].notes[0].startswith("failed: the right-click menu")
    assert "explorer failed" in results["data"].notes[0]
    assert "explorer" in read_manifest(home)


def test_the_socket_goes_and_its_shared_folder_only_when_empty(
    home: TctHome, env: InstallEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    if sys.platform == "win32":
        pytest.skip("a named pipe leaves nothing on disk")
    shared = Path(tempfile.mkdtemp(prefix="tct-sock-"))  # short: a socket path has ~100 bytes
    ours = shared / "ours.sock"
    monkeypatch.setattr(uninstall_mod, "resolve", lambda h: Endpoint(h, str(ours)))

    def bind(path: Path) -> None:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(path))

    try:
        bind(ours)
        (shared / "other-home.sock").write_bytes(b"")
        result = uninstall_all(home, env, remove_data=False)[-3]
        assert result.changes == [f"remove {ours}"]
        assert [p.name for p in shared.iterdir()] == ["other-home.sock"]
        (shared / "other-home.sock").unlink()
        bind(ours)
        result = uninstall_all(home, env, remove_data=False)[-3]
        assert result.changes == [f"remove {ours}", f"remove {shared}"] and not shared.exists()
    finally:
        shutil.rmtree(shared, ignore_errors=True)


def test_no_keyring_is_a_note(
    home: TctHome, env: InstallEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(providers, "make_keystore", lambda: KeyStore(FailingKeyring()))
    update_user_config(home, {"providers": {"mine": {"model": "m"}}})
    results = {r.runtime: r for r in uninstall_all(home, env, remove_data=False)}
    assert "not available" in results["keyring"].notes[0]
    assert load_user_config(home).providers  # not a setup key: it goes only with the data


@pytest.fixture
def daemon_home(monkeypatch: pytest.MonkeyPatch) -> Iterator[TctHome]:
    """A short real home (``tests/daemon/conftest.py`` explains why) with no in-process core."""
    root = Path(tempfile.mkdtemp(prefix="tct-")).resolve()
    monkeypatch.setenv("TCT_HOME", str(root))
    monkeypatch.delenv("TCT_IN_PROCESS", raising=False)
    (root / "config.toml").write_text("[daemon]\nidle_timeout = 20\n", encoding="utf-8")
    home = TctHome(root)
    yield home
    kill_daemon(home)
    shutil.rmtree(root, ignore_errors=True)


def test_a_running_daemon_is_stopped_before_its_folder_goes(
    daemon_home: TctHome, env: InstallEnv
) -> None:
    async def start() -> int:
        async with DaemonClient(daemon_home) as client:
            return int((await client.connect())["pid"])

    pid = asyncio.run(start())
    results = uninstall_all(daemon_home, env, remove_data=True)
    assert results[0].changes == ["stop the daemon"] and not results[0].notes
    assert wait_until(lambda: not pid_alive(pid), 5)
    assert not daemon_home.root.exists(), results[-2]
