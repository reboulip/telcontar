"""Updates: which release is newer, what is run and what is refused, the skills after one. The MSI
itself is played on Windows by ``packaging/windows/msi_check.ps1``."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from telcontar.cli.main import app
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.install import manage, update
from telcontar.install.manage import install, read_manifest, refresh_skills
from telcontar.install.runtimes import InstallEnv

MSI = b"an installer" * 100
runner = CliRunner()


def release(version: str, *, digest: str | None = None, draft: bool = False) -> dict[str, Any]:
    sha = digest or "sha256:" + hashlib.sha256(MSI).hexdigest()
    asset = {"digest": sha, "size": len(MSI), "browser_download_url": "http://evil"}
    names = [f"telcontar-{version}-windows-{arch}.msi" for arch in ("x64", "arm64")]
    assets = [{"name": name, **asset} for name in names]
    return {"tag_name": f"v{version}", "draft": draft, "assets": assets}


class GitHub:
    def __init__(self) -> None:
        self.releases: list[Any] = [release("2.0.0"), release("2.1.0"), release("2.2.0rc1")]
        self.msi = MSI
        self.asked: list[str] = []

    def __call__(self, url: str) -> io.BytesIO:
        self.asked.append(url)
        return io.BytesIO(json.dumps(self.releases).encode() if "/api." in url else self.msi)


class Installer:
    """What ``msiexec`` would be: it ends at once with ``returncode``."""

    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode
        self.ran: list[bytes] = []

    def __call__(self, home: TctHome, msi: Path) -> Installer:
        self.ran.append(msi.read_bytes())
        return self

    def poll(self) -> int:
        return self.returncode


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with InProcessClient(TctHome(tct_home)) as found:
        yield found


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> GitHub:
    found = GitHub()
    monkeypatch.setattr(update, "open_url", found)
    monkeypatch.setattr(update, "how_installed", lambda: "msi")
    # A fixed version of our own, or these tests break at each release.
    monkeypatch.setattr(update.newest, "__defaults__", ("2.0.0",))
    return found


@pytest.fixture
def installer(monkeypatch: pytest.MonkeyPatch) -> Installer:
    found = Installer()
    monkeypatch.setattr(update, "start", found)
    return found


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        ("2.0.0", "2.1.0"),
        ("2.1.0", None),
        ("2.1.0rc3", "2.2.0rc1"),  # a pre-release only for who runs one
        ("2.0.0.dev0", "2.2.0rc1"),
        ("2.3.0", None),
        ("0.0.0+unknown", "2.1.0"),
    ],
)
def test_the_newest_release_above_this_one(
    github: GitHub, current: str, expected: str | None
) -> None:
    github.releases += [release("9.0.0", draft=True), {**release("1.0.0"), "tag_name": "nightly"}]
    found = update.newest(current)
    assert (found.version if found else None) == expected
    if found:  # built here, whatever address the answer gives
        assert found.msi_url and found.msi_url.startswith(f"{update.PAGES}/download/v")


@pytest.mark.parametrize(("python", "arch"), [("win-amd64", "x64"), ("win-arm64", "arm64")])
def test_the_msi_is_the_one_of_this_architecture(
    github: GitHub, monkeypatch: pytest.MonkeyPatch, python: str, arch: str
) -> None:
    monkeypatch.setattr(update.sysconfig, "get_platform", lambda: python)
    found = update.newest("2.0.0")
    assert found and found.msi_url and found.msi_url.endswith(f"-windows-{arch}.msi")
    del github.releases[1]["assets"][0 if arch == "x64" else 1]
    found = update.newest("2.0.0")
    assert found and found.msi_url is None  # never the other one


def test_no_answer_is_an_error_with_a_way_out(monkeypatch: pytest.MonkeyPatch) -> None:
    def offline(url: str) -> None:
        raise OSError("no network")

    monkeypatch.setattr(update, "open_url", offline)
    with pytest.raises(TctError) as caught:
        update.newest()
    assert caught.value.code == ErrorCode.update_failed and update.PAGES in caught.value.hint


async def test_the_app_downloads_checks_and_runs_the_msi(
    client: InProcessClient, github: GitHub, installer: Installer
) -> None:
    found = await client.call("update.check", {})
    assert (found["latest"], found["how"]) == ("2.1.0", "msi")
    job = await client.call("update.apply", {"version": found["latest"]})
    done = await client.job_wait(job["job_id"], 30)
    assert done["state"] == "succeeded" and installer.ran == [MSI]
    for method, params in (("update.check", {}), ("update.apply", {"version": "2.1.0"})):
        with pytest.raises(TctError) as caught:
            await client.engine.call(method, params, actor="mcp:model")
        assert caught.value.code == ErrorCode.approval_required


@pytest.mark.parametrize("wrong", ["file", "longer", "version"])
async def test_a_wrong_file_or_version_is_never_run(
    client: InProcessClient, github: GitHub, installer: Installer, tct_home: Path, wrong: str
) -> None:
    if wrong != "version":
        github.msi = b"something else" if wrong == "file" else MSI + b"more"
    job = await client.call("update.apply", {"version": "2.0.0" if wrong == "version" else "2.1.0"})
    done = await client.job_wait(job["job_id"], 30)
    assert done["state"] == "failed" and installer.ran == []
    assert not (tct_home / "updates" / "telcontar.msi").exists()


async def test_a_refusal_of_the_installer_is_told(
    client: InProcessClient, github: GitHub, installer: Installer
) -> None:
    installer.returncode = 1625
    job = await client.call("update.apply", {"version": "2.1.0"})
    done = await client.job_wait(job["job_id"], 30)
    assert done["error"]["code"] == "update_failed" and "1625" in done["error"]["message"]


async def test_the_machine_policy_can_forbid_it(
    client: InProcessClient, github: GitHub, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from telcontar.core import machinepolicy

    path = tmp_path / "policy.toml"
    path.write_text("[allow]\nupdates = false\n", encoding="utf-8")
    monkeypatch.setattr(machinepolicy, "policy_file", lambda: path)
    monkeypatch.setattr(machinepolicy, "untrusted", lambda _path: None)
    for method, params in (
        ("update.check", {}),
        ("settings.save", {"check_updates": True}),
    ):
        with pytest.raises(TctError) as caught:
            await client.call(method, params)
        assert caught.value.code == ErrorCode.policy_locked
        assert caught.value.data["source"] == str(path)
    assert "updates.check" in (await client.call("settings.get", {}))["locked"]
    assert github.asked == []


async def test_the_setting_is_on_until_the_user_turns_it_off(client: InProcessClient) -> None:
    assert (await client.call("settings.get", {}))["check_updates"] is True
    assert (await client.call("settings.save", {"check_updates": False}))["check_updates"] is False
    assert (await client.call("settings.get", {}))["check_updates"] is False


def test_the_command_line(github: GitHub, installer: Installer, monkeypatch: Any) -> None:
    looked = runner.invoke(app, ["update", "--check", "--json"])
    assert json.loads(looked.output)["latest"] == "2.1.0" and installer.ran == []
    assert (
        runner.invoke(app, ["update"]).exit_code == 0 and installer.ran == []
    )  # no terminal: asks nothing
    done = runner.invoke(app, ["update", "--yes"])
    assert done.exit_code == 0 and installer.ran == [MSI], done.output
    monkeypatch.setattr(update, "how_installed", lambda: "uv")
    assert update.UV_COMMAND in runner.invoke(app, ["update", "--yes"]).output
    assert len(installer.ran) == 1


def test_the_skills_follow_the_version_unless_the_user_changed_them(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, env = TctHome(tct_home), InstallEnv(tmp_path / "me", "linux")
    source = tmp_path / "skills"

    def ship(**texts: str) -> None:
        for name, text in texts.items():
            (source / name).mkdir(parents=True, exist_ok=True)
            (source / name / "SKILL.md").write_text(text, encoding="utf-8")

    monkeypatch.setattr(manage, "SKILLS_SOURCE", source)
    ship(plain="1", edited="1", removed="1")
    assert refresh_skills(home) == []  # nothing connected: nothing written
    install("claude-code", home, env)
    config = (env.home / ".claude.json").read_bytes()
    target = env.home / ".claude" / "skills"
    (target / "edited" / "SKILL.md").write_text("mine", encoding="utf-8")
    (target / "removed" / "SKILL.md").unlink()
    ship(plain="2", edited="2", removed="2", fresh="2")
    assert len(refresh_skills(home)) == 2
    found = {p.parent.name: p.read_text(encoding="utf-8") for p in target.glob("*/SKILL.md")}
    assert found == {"plain": "2", "edited": "mine", "fresh": "2"}
    assert (env.home / ".claude.json").read_bytes() == config
    assert str(target / "fresh" / "SKILL.md") in read_manifest(home)["claude-code"]["skills"]
    assert refresh_skills(home) == []
