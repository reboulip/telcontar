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
    _write(home, "language = 'de'\n[providers]\nname = 'y'\n[runtime]\nname = 'x'\n")
    config = load_user_config(home)
    assert config.model_extra == {"providers": {"name": "y"}, "runtime": {"name": "x"}}


def test_routing_and_models_are_typed_with_the_g0_defaults(home: TctHome) -> None:
    _write(home, "[routing]\nclassify = 'local'\n[models]\nmirror = 'file:///m'\n")
    config = load_user_config(home)
    assert config.routing.classify == "local" and config.routing.entities == "local"
    assert config.routing.prequalify == "runtime" and config.models.mirror == "file:///m"
    _write(home, "[routing]\nclassify = 'cloud'\n")
    with pytest.raises(TctError):
        load_user_config(home)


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


def test_update_creates_the_file_and_merges_tables_without_losing_the_rest(home: TctHome) -> None:
    from telcontar.core.userconfig import update_user_config

    update_user_config(home, {"providers": {"azure": {"base_url": "https://x", "model": "gpt-5"}}})
    assert load_user_config(home).model_extra == {
        "providers": {"azure": {"base_url": "https://x", "model": "gpt-5"}}
    }
    _write(home, "# mine\nlanguage = 'fr'\n[providers.azure]\nmodel = 'old'\n")
    update_user_config(home, {"providers": {"mammouth": {"model": "m"}, "azure": {"model": "new"}}})
    text = home.config_file.read_text(encoding="utf-8")
    assert "# mine" in text and "language = 'fr'" in text  # comments and keys survive
    config = load_user_config(home)
    assert config.language == "fr"
    assert config.model_extra == {
        "providers": {"azure": {"model": "new"}, "mammouth": {"model": "m"}}
    }


def test_update_refuses_a_broken_file_and_leaves_it(home: TctHome) -> None:
    from telcontar.core.userconfig import update_user_config

    _write(home, "this is = not [toml")
    with pytest.raises(TctError) as caught:
        update_user_config(home, {"language": "en"})
    assert caught.value.code == ErrorCode.config_invalid
    assert home.config_file.read_text(encoding="utf-8") == "this is = not [toml"
