"""The local store of weights: pull from a ``file://`` mirror, verify, and the failure reasons."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.inference import store
from tests.support.tier0 import PAYLOADS, install, make_mirror, tiny_entry


@pytest.fixture
def home(tmp_path: Path) -> TctHome:
    return TctHome(tmp_path / "home")


def reason(caught: pytest.ExceptionInfo[TctError]) -> str:
    assert caught.value.code == ErrorCode.model_unavailable
    return str((caught.value.data or {})["reason"])


def test_a_pull_from_a_mirror_installs_every_file_and_a_second_pull_downloads_nothing(
    home: TctHome, tmp_path: Path
) -> None:
    entry = tiny_entry()
    mirror = make_mirror(tmp_path / "mirror", entry)
    assert not store.installed(home, entry) and store.missing_files(home, entry) == list(PAYLOADS)
    seen: list[str] = []
    store.pull(home, entry, mirror, seen.append)
    assert store.installed(home, entry) and len(seen) == 2 and store.verify(home, entry) == []
    store.pull(home, entry, tmp_path / "gone", seen.append)  # nothing missing: the mirror is unused
    assert len(seen) == 2


def test_a_file_with_other_bytes_is_not_kept(home: TctHome, tmp_path: Path) -> None:
    entry = tiny_entry()
    mirror = make_mirror(tmp_path / "mirror", entry, {**PAYLOADS, "onnx/a.onnx": b"x" * 100})
    with pytest.raises(TctError) as caught:
        store.pull(home, entry, mirror)
    assert reason(caught) == "hash_mismatch"
    target = store.file_path(home, entry, "onnx/a.onnx")
    part = target.with_name("a.onnx.part")
    assert not target.exists() and part.stat().st_size == 0  # nothing kept, space freed


def test_a_mirror_that_does_not_have_the_file_is_download_failed(
    home: TctHome, tmp_path: Path
) -> None:
    with pytest.raises(TctError) as caught:
        store.pull(home, tiny_entry(), (tmp_path / "empty").as_uri())
    assert reason(caught) == "download_failed"


def test_not_enough_disk_stops_before_any_download(
    home: TctHome, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = tiny_entry()
    mirror = make_mirror(tmp_path / "mirror", entry)
    monkeypatch.setattr(store, "DISK_MARGIN", 2**60)
    with pytest.raises(TctError) as caught:
        store.pull(home, entry, mirror)
    assert reason(caught) == "disk_full" and not store.installed(home, entry)


def test_verify_finds_a_missing_file_and_a_changed_one(home: TctHome) -> None:
    entry = tiny_entry()
    install(home, entry)
    store.file_path(home, entry, "onnx/a.onnx").write_bytes(b"y" * 100)  # same size, other bytes
    store.file_path(home, entry, "tokenizer.json").unlink()
    assert sorted(store.verify(home, entry)) == [
        ("onnx/a.onnx", "hash_mismatch"),
        ("tokenizer.json", "missing"),
    ]
    assert store.installed(home, entry) is False  # the missing file counts at once


def test_a_file_of_the_wrong_size_is_not_installed(home: TctHome) -> None:
    entry = tiny_entry()
    install(home, entry)
    store.file_path(home, entry, "onnx/a.onnx").write_bytes(b"short")
    assert store.missing_files(home, entry) == ["onnx/a.onnx"]


def test_the_default_source_is_huggingface_and_the_mirror_replaces_it() -> None:
    entry = tiny_entry()
    path = "https://huggingface.co/acme/tiny-model/resolve/" + "a" * 40 + "/tokenizer.json"
    assert store.url_for(entry, entry.files[1], None) == path
    assert store.url_for(entry, entry.files[1], "https://m.example/x/").startswith(
        "https://m.example/x/acme/tiny-model/resolve/"
    )


def test_the_weights_live_under_the_telcontar_home(home: TctHome) -> None:
    entry = tiny_entry()
    assert store.model_dir(home, entry) == home.models_dir / "acme--tiny-model" / ("a" * 12)
