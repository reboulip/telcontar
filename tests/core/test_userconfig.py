"""``config.toml`` loading: defaults, typed keys, raw extras, fail-closed errors."""

from __future__ import annotations

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.userconfig import load_user_config


def _write(home: TctHome, text: str) -> None:
    home.root.mkdir(parents=True, exist_ok=True)
    home.config_file.write_text(text, encoding="utf-8")


def test_missing_file_gives_defaults_and_creates_nothing(home: TctHome) -> None:
    config = load_user_config(home)
    assert config.schema_version == 1
    assert config.language is None
    assert not home.root.exists()


def test_typed_keys_load(home: TctHome) -> None:
    _write(home, "schema = 1\nlanguage = 'fr'\n")
    config = load_user_config(home)
    assert (config.schema_version, config.language) == (1, "fr")


def test_other_tables_stay_as_raw_data(home: TctHome) -> None:
    _write(home, "language = 'de'\n[routing]\nentities = 'local'\n[runtime]\nname = 'x'\n")
    config = load_user_config(home)
    assert config.model_extra == {"routing": {"entities": "local"}, "runtime": {"name": "x"}}


def test_a_bom_from_notepad_is_accepted(home: TctHome) -> None:
    home.root.mkdir(parents=True)
    home.config_file.write_bytes(b"\xef\xbb\xbflanguage = 'en'\n")
    assert load_user_config(home).language == "en"


@pytest.mark.parametrize("text", ["language = 'es'\n", "schema = 0\n", "language = 3\n"])
def test_invalid_values_fail_closed(home: TctHome, text: str) -> None:
    _write(home, text)
    with pytest.raises(TctError) as caught:
        load_user_config(home)
    assert caught.value.code == ErrorCode.config_invalid
    assert str(home.config_file) in caught.value.hint


def test_broken_toml_fails_closed(home: TctHome) -> None:
    _write(home, "language = = 'fr'\n")
    with pytest.raises(TctError) as caught:
        load_user_config(home)
    assert caught.value.code == ErrorCode.config_invalid
