"""TOML helpers: BOM handling, error codes, comment-preserving rewrite."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.tomlfile import dump_toml_document, load_toml_document, read_toml


def test_read_strips_a_utf8_bom(tmp_path: Path) -> None:
    path = tmp_path / "a.toml"
    path.write_bytes(b"\xef\xbb\xbfname = 'x'\n")
    assert read_toml(path) == {"name": "x"}
    assert load_toml_document(path)["name"] == "x"


def test_syntax_error_raises_the_requested_code(tmp_path: Path) -> None:
    path = tmp_path / "a.toml"
    path.write_text("name = = 1\n", encoding="utf-8")
    with pytest.raises(TctError) as default:
        read_toml(path)
    assert default.value.code == ErrorCode.config_invalid
    with pytest.raises(TctError) as chosen:
        read_toml(path, error_code=ErrorCode.kb_invalid)
    assert chosen.value.code == ErrorCode.kb_invalid
    with pytest.raises(TctError):
        load_toml_document(path)


def test_invalid_utf8_is_an_error_not_a_crash(tmp_path: Path) -> None:
    path = tmp_path / "a.toml"
    path.write_bytes(b"name = '\xff\xfe'\n")
    with pytest.raises(TctError) as caught:
        read_toml(path)
    assert caught.value.code == ErrorCode.config_invalid


def test_rewrite_keeps_comments_order_and_unknown_keys(tmp_path: Path) -> None:
    path = tmp_path / "kb.toml"
    path.write_text("# my base\nschema = 1\nfuture_key = 'kept'  # from a newer version\n", "utf-8")
    document = load_toml_document(path)
    document["name"] = "Project"
    dump_toml_document(path, document)
    text = path.read_text(encoding="utf-8")
    assert "# my base" in text
    assert "future_key = 'kept'  # from a newer version" in text
    assert text.index("schema") < text.index("future_key") < text.index("name")


def test_dump_creates_parents_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "er" / "config.toml"
    document = load_toml_document(_write(tmp_path / "src.toml", "a = 1\n"))
    dump_toml_document(path, document)
    assert read_toml(path) == {"a": 1}
    assert [p.name for p in path.parent.iterdir()] == ["config.toml"]


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path
