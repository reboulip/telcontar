"""``tct install`` / ``tct uninstall``: formats, merge, backup, idempotence, exact undo (AG6)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from telcontar.cli.main import app
from telcontar.core.home import TctHome
from telcontar.install.manage import BEGIN, END, install, manifest_path
from telcontar.install.runtimes import RUNTIMES, InstallEnv
from telcontar.install.uninstall import uninstall

SKILL = "tct-check/SKILL.md"


@pytest.fixture
def env(tmp_path: Path) -> InstallEnv:
    home = tmp_path / "home"
    home.mkdir()
    return InstallEnv(home, "linux")


@pytest.fixture
def tct(tct_home: Path) -> TctHome:
    return TctHome(tct_home)


def paths(runtime_id: str, env: InstallEnv) -> tuple[Path, Path | None]:
    runtime = RUNTIMES[runtime_id]
    skills = runtime.skills(env) if runtime.skills else None
    return runtime.config(env), skills


@pytest.mark.parametrize(
    ("runtime_id", "container", "expected"),
    [
        ("claude-code", ("mcpServers",), {"type": "stdio", "command": "tct", "args": ["mcp"]}),
        ("claude-desktop", ("mcpServers",), {"command": "tct", "args": ["mcp"]}),
        (
            "opencode",
            ("mcp", "servers"),
            {"type": "local", "command": ["tct", "mcp"], "enabled": True, "protocol": "2026-07-28"},
        ),
        ("vscode", ("servers",), {"type": "stdio", "command": "tct", "args": ["mcp"]}),
    ],
)
def test_json_runtimes_get_their_own_entry_shape(
    runtime_id: str, container: tuple[str, ...], expected: dict, env: InstallEnv, tct: TctHome
) -> None:
    install(runtime_id, tct, env)
    config, skills = paths(runtime_id, env)
    node = json.loads(config.read_text(encoding="utf-8"))
    for key in container:
        node = node[key]
    assert node["telcontar"] == expected
    assert (skills is not None) == (runtime_id in {"claude-code", "opencode"})
    if skills:
        assert (skills / SKILL).read_text(encoding="utf-8").startswith("---\nname: tct-check")


def test_merge_keeps_other_keys_and_makes_a_backup(env: InstallEnv, tct: TctHome) -> None:
    config, _ = paths("claude-code", env)
    original = json.dumps({"theme": "dark", "mcpServers": {"other": {"command": "x"}}}, indent=4)
    config.write_text(original, encoding="utf-8")
    install("claude-code", tct, env)
    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["theme"] == "dark" and set(data["mcpServers"]) == {"other", "telcontar"}
    backups = list((tct.root / "install" / "backups").glob("claude-code-*.bak"))
    assert [b.read_text(encoding="utf-8") for b in backups] == [original]


def test_a_second_install_changes_nothing(env: InstallEnv, tct: TctHome) -> None:
    install("opencode", tct, env)
    config, _ = paths("opencode", env)
    before, manifest = config.read_bytes(), manifest_path(tct).read_bytes()
    again = install("opencode", tct, env)
    assert again.unchanged and config.read_bytes() == before
    assert manifest_path(tct).read_bytes() == manifest
    assert len(list((tct.root / "install" / "backups").glob("*"))) == 0  # created, never backed up


def test_dry_run_writes_nothing(env: InstallEnv, tct: TctHome) -> None:
    result = install("claude-code", tct, env, dry_run=True)
    assert result.changes and not paths("claude-code", env)[0].exists()
    assert not tct.root.joinpath("install").exists()


def test_uninstall_restores_the_original_bytes(env: InstallEnv, tct: TctHome) -> None:
    config, skills = paths("claude-code", env)
    original = '{ "mcpServers": {"other": {"command": "x"}},\n  "keep":   1 }\n'
    config.write_text(original, encoding="utf-8")
    install("claude-code", tct, env)
    assert config.read_text(encoding="utf-8") != original
    uninstall("claude-code", tct, env)
    assert config.read_text(encoding="utf-8") == original
    assert skills is not None and not (skills / "tct-check").exists()
    assert "claude-code" not in json.loads(manifest_path(tct).read_text(encoding="utf-8"))


def test_uninstall_removes_a_file_it_created(env: InstallEnv, tct: TctHome) -> None:
    config, _ = paths("vscode", env)
    install("vscode", tct, env)
    assert config.exists()
    uninstall("vscode", tct, env)
    assert not config.exists()


def test_uninstall_after_the_user_edited_the_file_removes_only_the_entry(
    env: InstallEnv, tct: TctHome
) -> None:
    config, _ = paths("claude-desktop", env)
    install("claude-desktop", tct, env)
    data = json.loads(config.read_text(encoding="utf-8"))
    data["added_later"] = True
    config.write_text(json.dumps(data), encoding="utf-8")
    result = uninstall("claude-desktop", tct, env)
    left = json.loads(config.read_text(encoding="utf-8"))
    assert left == {"mcpServers": {}, "added_later": True} and result.changes


def test_a_file_with_comments_is_not_edited(env: InstallEnv, tct: TctHome) -> None:
    config, _ = paths("vscode", env)
    config.parent.mkdir(parents=True)
    text = '{\n  // my servers\n  "servers": {}\n}\n'
    config.write_text(text, encoding="utf-8")
    result = install("vscode", tct, env)
    assert config.read_text(encoding="utf-8") == text
    assert result.snippet and '"telcontar"' in result.snippet and result.notes
    assert not manifest_path(tct).exists()


def test_an_edited_skill_is_never_overwritten(env: InstallEnv, tct: TctHome) -> None:
    _, skills = paths("claude-code", env)
    assert skills is not None
    (skills / "tct-check").mkdir(parents=True)
    (skills / SKILL).write_text("mine", encoding="utf-8")
    result = install("claude-code", tct, env)
    assert (skills / SKILL).read_text(encoding="utf-8") == "mine"
    assert any("left alone" in note for note in result.notes)
    uninstall("claude-code", tct, env)
    assert (skills / SKILL).read_text(encoding="utf-8") == "mine"  # not ours: not removed


def test_a_skill_already_there_byte_for_byte_is_ours_and_uninstall_removes_it(
    env: InstallEnv, tct: TctHome
) -> None:
    _, skills = paths("claude-code", env)
    assert skills is not None
    install("claude-code", tct, env)
    manifest_path(tct).unlink()  # an earlier install whose record is gone (G5, x86 PC)
    assert not install("claude-code", tct, env).changes  # nothing to write: the files match
    assert (
        str(skills / SKILL)
        in json.loads(manifest_path(tct).read_text("utf-8"))["claude-code"]["skills"]
    )
    uninstall("claude-code", tct, env)
    assert not (skills / SKILL).exists()


@pytest.mark.parametrize("same", [True, False])
def test_an_entry_of_an_install_whose_record_is_gone_goes_too(
    env: InstallEnv, tct: TctHome, same: bool
) -> None:
    """G5, ARM64 laptop: the backup held the older entry, and uninstall put it back."""
    config, _ = paths("claude-desktop", env)
    config.parent.mkdir(parents=True)
    config.write_text('{"theme": "dark"}', encoding="utf-8")
    install("claude-desktop", tct, env, command="old-tct")
    manifest_path(tct).unlink()
    install("claude-desktop", tct, env, command="old-tct" if same else "new-tct")
    uninstall("claude-desktop", tct, env)
    assert json.loads(config.read_text(encoding="utf-8")) == {"theme": "dark", "mcpServers": {}}


def test_vibe_gets_a_marked_toml_block_and_loses_it(env: InstallEnv, tct: TctHome) -> None:
    import tomllib

    config, _ = paths("vibe", env)
    config.parent.mkdir(parents=True)
    config.write_text('model = "x"\n', encoding="utf-8")
    install("vibe", tct, env)
    data = tomllib.loads(config.read_text(encoding="utf-8"))
    assert data["mcp_servers"] == [
        {"name": "telcontar", "transport": "stdio", "command": "tct", "args": ["mcp"]}
    ]
    assert BEGIN in config.read_text(encoding="utf-8") and END in config.read_text(encoding="utf-8")
    config.write_text(config.read_text(encoding="utf-8") + "extra = 1\n", encoding="utf-8")
    uninstall("vibe", tct, env)
    assert config.read_text(encoding="utf-8") == 'model = "x"\nextra = 1\n'


def test_hermes_block_is_added_unless_the_section_exists(env: InstallEnv, tct: TctHome) -> None:
    config, skills = paths("hermes", env)
    config.parent.mkdir(parents=True)
    config.write_text("model: x\nmcp_servers:\n  a:\n    command: y\n", encoding="utf-8")
    result = install("hermes", tct, env)
    assert result.snippet and "mcp_servers:" in result.snippet
    assert "telcontar" not in config.read_text(encoding="utf-8")
    assert skills is not None and (skills / SKILL).exists()  # the skill is still copied
    config.write_text("model: x\n", encoding="utf-8")
    install("hermes", tct, env)
    assert "    command: tct" in config.read_text(encoding="utf-8")


def test_the_cli_lists_installs_and_uninstalls_in_a_fake_home(
    tmp_path: Path, tct_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = tmp_path / "fakehome"
    (fake / ".claude").mkdir(parents=True)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(fake))
    monkeypatch.setenv("APPDATA", str(fake / "AppData"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake / ".config"))
    runner = CliRunner()
    listed = json.loads(runner.invoke(app, ["install", "--list", "--json"]).stdout)["runtimes"]
    assert {r["runtime"]: r["found"] for r in listed}["claude-code"] is True
    out = runner.invoke(app, ["install", "claude-code"])
    flat = " ".join(out.output.split())
    assert out.exit_code == 0 and "deny rules" in flat and "Bash(rm:*)" in flat
    assert "mcpServers" in (fake / ".claude.json").read_text(encoding="utf-8")
    assert "already set up" in runner.invoke(app, ["install", "claude-code"]).output
    assert runner.invoke(app, ["install", "nope"]).exit_code == 2
    assert runner.invoke(app, ["uninstall", "claude-code"]).exit_code == 0
    assert not (fake / ".claude.json").exists()


def test_the_plugin_and_marketplace_files_agree() -> None:
    root = Path(__file__).parents[2]
    market = json.loads((root / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    entry = market["plugins"][0]
    plugin = root / entry["source"]
    manifest = json.loads((plugin / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    assert market["name"] and market["owner"]["name"] and manifest["name"] == entry["name"]
    server = json.loads((plugin / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    assert server["telcontar"] == {"command": "tct", "args": ["mcp"]}
    assert (plugin / "skills/tct-check/SKILL.md").is_file()


def test_a_second_install_after_an_edit_still_restores_the_first_backup(
    env: InstallEnv, tct: TctHome
) -> None:
    config, _ = paths("claude-code", env)
    original = '{"keep": 1}\n'
    config.write_text(original, encoding="utf-8")
    install("claude-code", tct, env)
    data = json.loads(config.read_text(encoding="utf-8"))
    data["mcpServers"]["telcontar"]["env"] = {"X": "1"}  # the user customised our entry
    config.write_text(json.dumps(data), encoding="utf-8")
    install("claude-code", tct, env)  # puts our entry back: a second backup is taken
    config.write_bytes(config.read_bytes())  # unchanged since the second install
    uninstall("claude-code", tct, env)
    assert "telcontar" not in config.read_text(encoding="utf-8")
    assert json.loads(config.read_text(encoding="utf-8"))["keep"] == 1


def test_uninstall_does_not_touch_paths_a_tampered_manifest_names(
    env: InstallEnv, tct: TctHome, tmp_path: Path
) -> None:
    from telcontar.install.manage import read_manifest, sha, write_atomic

    install("claude-code", tct, env)
    victim = tmp_path / "important.txt"
    victim.write_text("keep me", encoding="utf-8")
    manifest = read_manifest(tct)
    manifest["claude-code"]["skills"][str(victim)] = sha(victim.read_bytes())
    other = tmp_path / "other.json"
    other.write_text("{}", encoding="utf-8")
    manifest["claude-code"]["config"] = str(other)
    manifest["claude-code"]["created"] = True
    manifest["claude-code"]["after"] = sha(other.read_bytes())
    write_atomic(manifest_path(tct), json.dumps(manifest).encode("utf-8"))
    uninstall("claude-code", tct, env)
    assert victim.read_text(encoding="utf-8") == "keep me" and other.exists()


def test_the_written_file_keeps_its_mode_and_a_symlink_keeps_working(
    env: InstallEnv, tct: TctHome, tmp_path: Path
) -> None:
    import os
    import stat
    import sys

    if sys.platform == "win32":
        pytest.skip("POSIX modes and links")
    config, _ = paths("claude-code", env)
    real = tmp_path / "dotfiles" / "claude.json"
    real.parent.mkdir()
    real.write_text("{}", encoding="utf-8")
    os.chmod(real, 0o600)
    config.symlink_to(real)
    install("claude-code", tct, env)
    assert config.is_symlink() and "telcontar" in real.read_text(encoding="utf-8")
    assert stat.S_IMODE(real.stat().st_mode) == 0o600


def test_toml_that_the_block_would_break_is_not_edited(env: InstallEnv, tct: TctHome) -> None:
    config, _ = paths("vibe", env)
    config.parent.mkdir(parents=True)
    text = 'mcp_servers = [{ name = "x", command = "y" }]\n'
    config.write_text(text, encoding="utf-8")
    result = install("vibe", tct, env)
    assert config.read_text(encoding="utf-8") == text and result.snippet


def test_a_file_that_is_not_utf8_is_left_alone(env: InstallEnv, tct: TctHome) -> None:
    config, _ = paths("opencode", env)
    config.parent.mkdir(parents=True)
    config.write_bytes(b"\xff\xfe{}")
    result = install("opencode", tct, env)
    assert config.read_bytes() == b"\xff\xfe{}" and result.notes


def test_opencode_v2_keeps_its_servers_and_a_v1_file_keeps_its_shape(
    env: InstallEnv, tct: TctHome
) -> None:
    config, _ = paths("opencode", env)
    config.parent.mkdir(parents=True)
    v2 = {
        "mcp": {
            "timeout": {"startup": 1},
            "servers": {"other": {"type": "local", "command": ["x"]}},
        }
    }
    config.write_text(json.dumps(v2), encoding="utf-8")
    install("opencode", tct, env, command=r"C:\tools\tct.exe")
    servers = json.loads(config.read_text(encoding="utf-8"))["mcp"]["servers"]
    assert servers["other"] == v2["mcp"]["servers"]["other"]
    assert servers["telcontar"]["command"] == [r"C:\tools\tct.exe", "mcp"]
    assert servers["telcontar"]["protocol"] == "2026-07-28"

    v1 = {"mcp": {"other": {"type": "local", "command": ["x"], "enabled": True}}}
    config.write_text(json.dumps(v1), encoding="utf-8")
    (tct.root / "install" / "manifest.json").unlink()
    install("opencode", tct, env)
    mcp = json.loads(config.read_text(encoding="utf-8"))["mcp"]
    assert "servers" not in mcp and "protocol" not in mcp["telcontar"]


def test_uninstall_finds_an_entry_the_user_moved_and_tells_when_there_is_none(
    env: InstallEnv, tct: TctHome
) -> None:
    config, _ = paths("opencode", env)
    install("opencode", tct, env)
    data = json.loads(config.read_text(encoding="utf-8"))
    data["mcp"] = {"servers": {"telcontar": data["mcp"]["servers"]["telcontar"], "a": {}}}
    data["edited"] = True
    config.write_text(json.dumps(data), encoding="utf-8")
    assert uninstall("opencode", tct, env).changes
    assert json.loads(config.read_text(encoding="utf-8"))["mcp"] == {"servers": {"a": {}}}

    install("opencode", tct, env)
    data = json.loads(config.read_text(encoding="utf-8"))
    del data["mcp"]["servers"]["telcontar"]
    config.write_text(json.dumps(data) + " ", encoding="utf-8")
    before = config.read_bytes()
    result = uninstall("opencode", tct, env)
    assert not any("entry from" in c for c in result.changes)
    assert any("holds no telcontar entry" in n for n in result.notes)
    assert config.read_bytes() == before


def test_a_windows_path_is_valid_in_toml_and_yaml(env: InstallEnv, tct: TctHome) -> None:
    import tomllib

    import yaml

    path = r"C:\Users\me\.local\bin\tct.exe"
    install("vibe", tct, env, command=path)
    config, _ = paths("vibe", env)
    assert tomllib.loads(config.read_text(encoding="utf-8"))["mcp_servers"][0]["command"] == path
    install("hermes", tct, env, command=path)
    config, _ = paths("hermes", env)
    assert (
        yaml.safe_load(config.read_text(encoding="utf-8"))["mcp_servers"]["telcontar"]["command"]
        == path
    )


@pytest.mark.parametrize(
    ("runtime_id", "where"),
    [("opencode", ("mcp", "servers", "telcontar", "environment")),
     ("claude-desktop", ("mcpServers", "telcontar", "env"))],
)  # fmt: skip
def test_a_set_tct_home_goes_into_the_entry(
    runtime_id: str, where: tuple[str, ...], tmp_path: Path, tct: TctHome
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = InstallEnv(home, "linux", tct_home=str(tmp_path / "g4-home"))
    install(runtime_id, tct, env)
    node = json.loads(RUNTIMES[runtime_id].config(env).read_text(encoding="utf-8"))
    for key in where:
        node = node[key]
    assert node == {"TCT_HOME": str(tmp_path / "g4-home")}


def test_claude_desktop_from_the_store_gets_its_own_config(tmp_path: Path, tct: TctHome) -> None:
    home = tmp_path / "home"
    data = home / "AppData" / "Local" / "Claude-Data" / "claude_pzs8sxrjxfjjc"
    data.mkdir(parents=True)
    env = InstallEnv(home, "win32", appdata=home / "AppData" / "Roaming")
    assert RUNTIMES["claude-desktop"].config(env) == data / "claude_desktop_config.json"
    install("claude-desktop", tct, env)
    assert (
        "telcontar" in json.loads((data / "claude_desktop_config.json").read_text())["mcpServers"]
    )
    assert not (home / "AppData" / "Roaming" / "Claude").exists()
