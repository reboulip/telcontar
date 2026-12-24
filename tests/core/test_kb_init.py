"""``init_base``: writes only inside ``.tct/``, is idempotent, refuses dangerous folders."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.ids import is_ulid
from telcontar.core.repository.base import FILE_ATTRIBUTE_HIDDEN, _hide_on_windows, init_base
from telcontar.core.repository.kbtoml import read_kb_toml
from tests.support.clock import FakeClock
from tests.support.repository import counter_ids, tree_snapshot, write_lines


@pytest.fixture
def home(tct_home: Path) -> TctHome:
    return TctHome(tct_home)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "Projet SIRH"
    root.mkdir()
    write_lines(root / "a.txt", ["hello"])
    return root


def _init(home: TctHome, folder: Path, **extra: Any) -> Any:
    return init_base(
        home, folder, clock=FakeClock(), new_id=counter_ids().new, version="2.0.0-test", **extra
    )


def test_a_new_base_gets_an_id_a_name_and_the_generic_profile(home: TctHome, folder: Path) -> None:
    result = _init(home, folder)
    assert result.created is True and is_ulid(result.kb_id)
    assert (result.name, result.profile, result.schema) == ("Projet SIRH", "generic", 1)
    settings = read_kb_toml(folder / ".tct" / "kb.toml")
    assert settings.kb_id == result.kb_id
    assert settings.created == "2026-12-05T09:00:00.000Z"
    assert settings.created_by == "2.0.0-test"


def test_name_and_profile_can_be_given(home: TctHome, folder: Path) -> None:
    result = _init(home, folder, name="SIRH", profile="is_it_project")
    assert (result.name, result.profile) == ("SIRH", "is_it_project")


def test_nothing_is_written_outside_the_tct_folder(home: TctHome, folder: Path) -> None:
    before = tree_snapshot(folder)
    _init(home, folder)
    after = tree_snapshot(folder)
    assert {k: v for k, v in after.items() if not k.startswith(".tct/")} == before
    assert set(after) == {*before, ".tct/kb.toml", ".tct/journal/history-2026-12.jsonl"}
    assert not (folder / ".tctignore").exists() and not (folder / "README.md").exists()
    assert not home.root.exists()  # init touches no local state either


def test_a_second_init_reports_the_same_base_and_rewrites_nothing(
    home: TctHome, folder: Path
) -> None:
    first = _init(home, folder)
    snapshot = tree_snapshot(folder)
    second = init_base(
        home, folder, name="Other", clock=FakeClock(), new_id=counter_ids().new, version="9.9"
    )
    assert second.created is False
    assert (second.kb_id, second.name, second.root) == (first.kb_id, first.name, first.root)
    assert tree_snapshot(folder) == snapshot


def test_an_existing_but_broken_kb_toml_is_reported_not_replaced(
    home: TctHome, folder: Path
) -> None:
    write_lines(folder / ".tct" / "kb.toml", ["id = = 1"])
    with pytest.raises(TctError) as caught:
        _init(home, folder)
    assert caught.value.code == ErrorCode.kb_invalid
    assert (folder / ".tct" / "kb.toml").read_text(encoding="utf-8") == "id = = 1\n"


def test_a_tct_folder_without_kb_toml_gets_one_and_keeps_its_other_files(
    home: TctHome, folder: Path
) -> None:
    write_lines(folder / ".tct" / "memory.md", ["# notes"])
    assert _init(home, folder).created is True
    assert (folder / ".tct" / "memory.md").read_text(encoding="utf-8") == "# notes\n"


def test_portable_mode_is_not_available_yet(home: TctHome, folder: Path) -> None:
    with pytest.raises(TctError) as caught:
        _init(home, folder, portable=True)
    assert caught.value.code == ErrorCode.not_supported
    assert not (folder / ".tct").exists()


def test_the_folder_must_exist(home: TctHome, tmp_path: Path) -> None:
    for missing in (tmp_path / "nope", tmp_path / "base" / "a.txt"):
        with pytest.raises(TctError) as caught:
            _init(home, missing)
        assert caught.value.code == ErrorCode.invalid_argument
    write_lines(tmp_path / "file.txt", ["x"])
    with pytest.raises(TctError):
        _init(home, tmp_path / "file.txt")


def test_a_filesystem_root_is_refused(home: TctHome) -> None:
    with pytest.raises(TctError) as caught:
        _init(home, Path(os.path.abspath(os.sep)))
    assert caught.value.code == ErrorCode.invalid_argument
    assert "root" in caught.value.message


def test_the_users_home_directory_itself_is_refused_but_a_folder_below_it_is_not(
    home: TctHome, tmp_path: Path
) -> None:
    user_home = tmp_path / "users" / "me"
    (user_home / "Documents").mkdir(parents=True)
    with pytest.raises(TctError) as caught:
        _init(home, user_home, user_home=user_home)
    assert "home directory" in caught.value.message
    assert not (user_home / ".tct").exists()
    assert _init(home, user_home / "Documents", user_home=user_home).created is True


def test_without_a_known_home_directory_there_is_no_such_check(
    home: TctHome, tmp_path: Path
) -> None:
    (tmp_path / "users").mkdir()
    assert _init(home, tmp_path / "users", user_home=None).created is True


def test_telcontars_own_data_folder_and_everything_below_it_is_refused(tmp_path: Path) -> None:
    data = tmp_path / "data"
    (data / "kbs" / "x").mkdir(parents=True)
    for folder in (data, data / "kbs" / "x"):
        with pytest.raises(TctError) as caught:
            _init(TctHome(data), folder)
        assert "data folder" in caught.value.message


def test_a_base_may_contain_the_data_folder(tmp_path: Path) -> None:
    (tmp_path / "base" / "state").mkdir(parents=True)
    assert _init(TctHome(tmp_path / "base" / "state"), tmp_path / "base").created is True


class _FakeKernel32:
    def __init__(self, attributes: int) -> None:
        self.attributes = attributes
        self.set_to: int | None = None

    def GetFileAttributesW(self, path: str) -> int:  # noqa: N802
        return self.attributes

    def SetFileAttributesW(self, path: str, value: int) -> int:  # noqa: N802
        self.set_to = value
        return 1


def test_the_tct_folder_is_hidden_on_windows_keeping_its_other_attributes(tmp_path: Path) -> None:
    kernel = _FakeKernel32(0x10)  # DIRECTORY
    _hide_on_windows(tmp_path, platform="win32", kernel32=kernel)
    assert kernel.set_to == 0x10 | FILE_ATTRIBUTE_HIDDEN


def test_hiding_does_nothing_elsewhere_and_never_fails(tmp_path: Path) -> None:
    kernel = _FakeKernel32(0)
    _hide_on_windows(tmp_path, platform="linux", kernel32=kernel)
    assert kernel.set_to is None

    class Broken:
        def GetFileAttributesW(self, path: str) -> int:  # noqa: N802
            raise OSError("no")

    _hide_on_windows(tmp_path, platform="win32", kernel32=Broken())  # must not raise
    missing = _FakeKernel32(-1)  # the call failed: do not write attributes
    _hide_on_windows(tmp_path, platform="win32", kernel32=missing)
    assert missing.set_to is None


@pytest.mark.parametrize("refusal", [FileNotFoundError(2, "not found"), PermissionError(13, "no")])
def test_a_folder_the_system_protects_is_named_as_such(
    home: TctHome, folder: Path, monkeypatch: pytest.MonkeyPatch, refusal: OSError
) -> None:
    """Defender's controlled folder access answers "file not found" to a new folder (issue #84)."""

    def refuse(self: Path, *args: Any, **kwargs: Any) -> None:
        raise refusal

    monkeypatch.setattr(Path, "mkdir", refuse)
    with pytest.raises(TctError) as caught:
        _init(home, folder)
    assert caught.value.code == ErrorCode.write_refused
    assert caught.value.data == {"path": str(folder), "can_allow": False}
