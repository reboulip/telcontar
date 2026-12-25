"""``tct setup`` (AL5a): the plan first, then the changes, recorded for ``tct uninstall setup``;
the same answers twice change nothing the second time. Everything happens in a fake home."""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

import pytest
from click.testing import Result
from typer.testing import CliRunner

from telcontar.agent import providers
from telcontar.cli.commands import plan
from telcontar.cli.main import app
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import load_user_config
from telcontar.core import winregistry
from telcontar.install import explorer
from telcontar.install.manage import manifest_path
from telcontar.install.setup import read_answers
from tests.support.fake_llm import FakeLLM
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import build_tree

KEY = "sk-test-not-a-real-key"
runner = CliRunner()


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    fake = tmp_path / "fakehome"
    (fake / ".claude").mkdir(parents=True)  # Claude Code is found
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(fake))
    monkeypatch.setenv("APPDATA", str(fake / "AppData"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake / ".config"))
    return fake


@pytest.fixture
def keys(monkeypatch: pytest.MonkeyPatch) -> KeyStore:
    store = KeyStore(InMemoryKeyring())
    monkeypatch.setattr(providers, "make_keystore", lambda: store)
    return store


def tct(*args: str, code: int = 0, input: str | None = None) -> Result:
    result = runner.invoke(app, list(args), input=input)
    assert result.exit_code == code, result.output
    return result


def answers_file(tmp_path: Path, url: str, base: Path) -> Path:
    path = tmp_path / "answers.toml"
    path.write_text(
        f"""language = "fr"
runtimes = ["claude-code"]
base = {json.dumps(str(base))}
profile = "generic"

[provider]
id = "fake"
base_url = "{url}"
model = "fake-model"
price_input_per_m = 1.0
price_output_per_m = 2.0
key_env = "TCT_TEST_PROVIDER_KEY"
""",
        encoding="utf-8",
    )
    return path


def test_an_answer_file_never_holds_a_key(tmp_path: Path) -> None:
    path = tmp_path / "a.toml"
    for body in (
        '[provider]\nbase_url = "https://x"\nmodel = "m"\nkey = "sk-1"\n',
        'language = "fr"\nnope = 1\n',
    ):
        path.write_text(body, encoding="utf-8")
        with pytest.raises(TctError) as caught:
            read_answers(path)
        assert caught.value.code == ErrorCode.invalid_argument
    assert "key_env" in str(caught.value.message) or "nope" in caught.value.message


def test_a_silent_setup_lists_makes_records_and_takes_back_its_changes(
    tmp_path: Path, tct_home: Path, fake_home: Path, keys: KeyStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 3)
    monkeypatch.setenv("TCT_TEST_PROVIDER_KEY", KEY)
    home = TctHome(tct_home)
    with FakeLLM(key=KEY) as fake:
        answers = str(answers_file(tmp_path, fake.url, base))
        planned = json.loads(tct("setup", "--answers", answers, "--dry-run", "--json").stdout)
        changes = {s["name"]: s["changes"] for s in planned["plan"]}
        assert changes["language"] and changes["runtimes"] and len(changes["provider"]) == 3
        assert changes["base"] and not changes["models"]
        assert not home.config_file.exists() and not (base / ".tct").exists()
        assert not (fake_home / ".claude.json").exists() and not keys.has("fake")

        done = json.loads(tct("setup", "--answers", answers, "--json").stdout)["done"]
        notes = {s["name"]: " ".join(s["notes"]) for s in done}
        assert "deny rules" in notes["runtimes"] and "Bash(rm:*)" in notes["runtimes"]
        assert "first discovery reads about 3 of its 3 documents" in notes["base"]
        assert "USD at your price" in notes["base"]
        assert "fake-model answers" in notes["check"] and "Claude Code" in notes["check"]
        assert fake.requests and fake.requests[0]["authorization"] == f"Bearer {KEY}"
        before = manifest_path(home).read_bytes()
        again = json.loads(tct("setup", "--answers", answers, "--dry-run", "--json").stdout)
        assert not [c for s in again["plan"] for c in s["changes"]]
        tct("setup", "--answers", answers, "--json")
        assert manifest_path(home).read_bytes() == before
    config = load_user_config(home)
    assert config.language == "fr" and config.runtime.provider == "fake"
    assert keys.get("fake") == KEY and (base / ".tct").is_dir()
    assert not (fake_home / ".claude" / "settings.json").exists()  # deny rules: printed only
    record = json.loads(manifest_path(home).read_text(encoding="utf-8"))["setup"]
    assert record == {
        "config": ["language", "providers.fake", "runtime.provider"],
        "keyring": ["fake"],
        "models": [],
        "bases": [str(base.resolve())],
    }

    out = " ".join(tct("uninstall", "setup", "claude-code").output.split())
    assert "remove the key of provider fake" in out and "the base stays" in out
    config = load_user_config(home)
    assert config.language is None and config.runtime.provider is None and not config.providers
    assert not keys.has("fake") and (base / ".tct").is_dir()
    assert "setup" not in json.loads(manifest_path(home).read_text(encoding="utf-8"))
    assert "nothing recorded" in tct("uninstall", "setup").output


def test_setup_asks_at_a_terminal_and_needs_an_answer_file_elsewhere(
    tct_home: Path, fake_home: Path, keys: KeyStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = tct("setup", code=2)
    assert "--answers" in refused.output
    monkeypatch.setattr(plan, "interactive", lambda: True)
    # language, Claude Code, the right-click menu, own model, three local models, base folder, then the agreement
    declining = "de\ny\ny\nn\nn\nn\nn\n\nn\n"
    declined = tct("setup", input=declining, code=3)
    flat = " ".join(declined.output.split())
    assert "this machine:" in flat and "quality:" in flat and "licence" in flat
    assert "would set language = de" in flat and "would Claude Code" in flat
    assert not TctHome(tct_home).config_file.exists()
    tct("setup", input=declining[:-2] + "y\n")
    assert load_user_config(TctHome(tct_home)).language == "de"
    menu = winregistry.make_registry()
    assert menu is not None
    first = explorer.ROOTS[0] + r"\shell\01-open"
    assert menu.get("HKCU", first, "MUIVerb") == "Übersicht öffnen"  # the language just chosen
    assert "right-click of folders" not in tct("setup", input="de\nn\nn\nn\nn\n\n").output


def test_the_menu_of_an_answer_file_is_for_windows_only(
    tmp_path: Path, tct_home: Path, fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "menu.toml"
    path.write_text('check = false\nlanguage = "fr"\nexplorer = true\n', encoding="utf-8")
    monkeypatch.setattr(winregistry, "make_registry", lambda: None)
    refused = json.loads(tct("setup", "--answers", str(path), "--json", code=1).output)["error"]
    assert refused["code"] == "not_supported"
    assert not TctHome(tct_home).config_file.exists()  # refused in the plan: nothing was changed


def provider_answers(tmp_path: Path, extra: str = "") -> Path:
    path = tmp_path / "provider.toml"
    path.write_text(
        f"""check = false
{extra}
[provider]
id = "fake"
base_url = "http://127.0.0.1:9/v1"
model = "fake-model"
key_env = "TCT_TEST_PROVIDER_KEY"
""",
        encoding="utf-8",
    )
    return path


def test_a_setup_that_fails_partway_still_records_what_it_changed(
    tmp_path: Path, tct_home: Path, fake_home: Path, keys: KeyStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from telcontar.install import setup as setup_module
    from telcontar.install.runtimes import InstallEnv
    from telcontar.install.setup import Setup

    def boom(s: Setup, apply: bool) -> None:
        raise TctError(ErrorCode.internal, "the download failed")

    monkeypatch.setattr(setup_module, "_models", boom)
    home = TctHome(tct_home)
    answers = read_answers(provider_answers(tmp_path, 'language = "fr"'))
    with pytest.raises(TctError):
        asyncio.run(
            setup_module.run(Setup(answers, home, InstallEnv.from_os(), key=KEY), apply=True)
        )
    record = json.loads(manifest_path(home).read_text(encoding="utf-8"))["setup"]
    assert record["config"] == ["language", "providers.fake", "runtime.provider"]
    assert record["keyring"] == ["fake"] and keys.get("fake") == KEY


def test_uninstall_keeps_a_provider_that_setup_did_not_change(
    tmp_path: Path, tct_home: Path, fake_home: Path, keys: KeyStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TCT_TEST_PROVIDER_KEY", KEY)
    home, answers = TctHome(tct_home), str(provider_answers(tmp_path))
    tct("setup", "--answers", answers)  # the provider is there, as if the app had set it up
    manifest = json.loads(manifest_path(home).read_text(encoding="utf-8"))
    del manifest["setup"]
    manifest_path(home).write_text(json.dumps(manifest), encoding="utf-8")
    keys.delete("fake")
    tct("setup", "--answers", answers)  # only the key changes now
    record = json.loads(manifest_path(home).read_text(encoding="utf-8"))["setup"]
    assert record["config"] == [] and record["keyring"] == ["fake"]
    tct("uninstall", "setup")
    config = load_user_config(home)
    assert "fake" in config.providers and config.runtime.provider == "fake"


def test_a_relative_base_is_resolved_by_the_cli_and_refused_by_the_plan(
    tmp_path: Path, tct_home: Path, fake_home: Path, keys: KeyStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from telcontar.install.runtimes import InstallEnv
    from telcontar.install.setup import Answers, Setup, run

    (tmp_path / "kbs").mkdir()
    monkeypatch.chdir(tmp_path)  # a relative folder that exists here, not in the TCT home
    with pytest.raises(TctError) as caught:
        asyncio.run(
            run(Setup(Answers(base="kbs"), TctHome(tct_home), InstallEnv.from_os()), apply=False)
        )
    assert caught.value.code == ErrorCode.invalid_argument
    answers = tmp_path / "base.toml"
    answers.write_text('base = "kbs"\ncheck = false\n', encoding="utf-8")
    planned = json.loads(tct("setup", "--answers", str(answers), "--dry-run", "--json").stdout)
    base = [c for s in planned["plan"] for c in s["changes"] if c.startswith("create a base")]
    assert str((tmp_path / "kbs").resolve()) in base[0]


def test_an_upgrade_from_1x_keeps_its_model_its_key_and_its_base(
    tmp_path: Path, tct_home: Path, fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from telcontar.install import setup as setup_module

    old = tmp_path / "dot-telcontar"
    old.mkdir()
    env = "LLM_BASE_URL=http://127.0.0.1:9/v1\nLLM_MODEL=old-model\n"
    (old / "config.env").write_text(env, encoding="utf-8")
    monkeypatch.setattr(setup_module, "legacy_1x_config_dir", lambda: old)
    ring = InMemoryKeyring({("telcontar", "llm_api_key"): "sk-1x"})
    monkeypatch.setattr(providers, "make_keystore", lambda: KeyStore(ring))
    base = tmp_path / "sirh"
    fixture = Path(__file__).resolve().parents[1] / "fixtures/organizer-1x/sirh-S"
    shutil.copytree(fixture, base)
    answers = tmp_path / "silent.toml"
    answers.write_text(f"check = false\nbase = {json.dumps(str(base))}\n", encoding="utf-8")
    shown = " ".join(tct("setup", "--answers", str(answers), "--dry-run").output.split())
    assert "copy the telcontar 1.x key" in shown and "migrate the telcontar 1.x base" in shown
    tct("setup", "--answers", str(answers))
    config = load_user_config(TctHome(tct_home))
    assert config.providers[config.runtime.provider or ""].model == "old-model"
    assert KeyStore(ring).get(config.runtime.provider or "") == "sk-1x"
    assert (base / ".tct").is_dir() and not (base / ".organizer").exists()
    assert (old / "config.env").read_text(encoding="utf-8") == env
