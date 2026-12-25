"""The local state root: ``TCT_HOME`` override, platformdirs default, untrusted kb ids."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import platformdirs
import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome, ensure_private_dir
from telcontar.core.ids import new_ulid


def test_env_override_is_read_at_call_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The module was imported long before this variable was set: it must still be seen.
    monkeypatch.setenv("TCT_HOME", str(tmp_path / "elsewhere"))
    assert TctHome.from_env().root == (tmp_path / "elsewhere").resolve()


def test_unset_or_empty_override_uses_platformdirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    for value in ("", "   "):
        monkeypatch.setenv("TCT_HOME", value)
        expected = platformdirs.user_data_path("telcontar", appauthor=False, roaming=False)
        assert TctHome.from_env().root == Path(expected)
    monkeypatch.delenv("TCT_HOME")
    assert TctHome.from_env().root == Path(expected)
    assert not (tmp_path / "xdg").exists()  # computing the path creates nothing


@pytest.mark.skipif(sys.platform != "win32", reason="Windows directory layout")
def test_windows_default_has_no_author_level(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TCT_HOME", raising=False)
    root = TctHome.from_env().root
    assert root.name == "telcontar"
    assert root.parent.name != "telcontar"


def test_override_expands_the_user_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("TCT_HOME", "~/tct")
    assert TctHome.from_env().root == (tmp_path / "tct").resolve()


def test_an_explicit_environ_mapping_wins_over_the_process_environment(tmp_path: Path) -> None:
    home = TctHome.from_env({"TCT_HOME": str(tmp_path / "given")})
    assert home.root == (tmp_path / "given").resolve()


def test_well_known_paths_hang_off_the_root(tmp_path: Path) -> None:
    home = TctHome(tmp_path)
    assert home.config_file == tmp_path / "config.toml"
    assert home.kbs_dir == tmp_path / "kbs"
    assert home.models_dir == tmp_path / "models"
    assert home.daemon_dir == tmp_path / "daemon"
    assert list(tmp_path.iterdir()) == []  # nothing was created


def test_kb_dir_accepts_a_ulid(tmp_path: Path) -> None:
    kb_id = new_ulid()
    assert TctHome(tmp_path).kb_dir(kb_id) == tmp_path / "kbs" / kb_id


@pytest.mark.parametrize(
    "kb_id",
    ["../outside", "..", "", "a/b", "C:\\evil", "01hzzzzzzzzzzzzzzzzzzzzzzz", "x" * 26],
)
def test_kb_dir_refuses_anything_that_is_not_a_ulid(tmp_path: Path, kb_id: str) -> None:
    with pytest.raises(TctError) as caught:
        TctHome(tmp_path).kb_dir(kb_id)
    assert caught.value.code == ErrorCode.kb_invalid


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_private_dir_is_created_with_mode_0700(tmp_path: Path) -> None:
    created = ensure_private_dir(tmp_path / "a" / "b")
    assert stat.S_IMODE(os.lstat(created).st_mode) == 0o700


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinks")
def test_private_dir_refuses_a_symlink(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    with pytest.raises(PermissionError):
        ensure_private_dir(tmp_path / "link")
