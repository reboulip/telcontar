"""``kb.profile``: the profile as the schema of an analysis."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from tests.support.scan import open_client, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


async def test_the_profile_lists_types_fields_and_guidance(
    client: InProcessClient, tmp_path: Path
) -> None:
    (tmp_path / "base").mkdir()
    kb = await start(client, tmp_path / "base")
    view = await client.call("kb.profile", {"kb": kb})
    assert view["id"] == "generic" and view["label"]
    assert [f["name"] for f in view["fields"] if f["required"]] == ["title", "type", "summary"]
    assert {"report", "minutes"} <= {t["id"] for t in view["document_types"]}
    assert all(t["label"] for t in view["document_types"]) and isinstance(view["body"], str)
    assert all(
        isinstance(f["evidence_required"], bool) and f["version"] >= 1 for f in view["fields"]
    )


async def test_saving_over_a_builtin_profile_creates_a_local_one_that_extends_it(
    client: InProcessClient, tmp_path: Path
) -> None:
    from telcontar.core.errors import ErrorCode, TctError
    from telcontar.core.repository.layout import Layout

    (tmp_path / "base").mkdir()
    kb = await start(client, tmp_path / "base")
    shown = await client.call("profile.get", {"kb": kb})
    assert shown["profile"] == "generic" and shown["digest"] is None
    assert shown["header"]["extends"] == "generic" and shown["header"]["id"] == "generic_local"
    assert "document_types" in shown["json_schema"]["properties"]

    header = {**shown["header"], "document_types": [{"id": "memo", "label": {"en": "Memo"}}]}
    saved = await client.call(
        "profile.save", {"kb": kb, "header": header, "body": "Our notes.", "digest": None}
    )
    assert saved["profile"] == "local" and saved["digest"] and saved["body"] == "Our notes."
    assert (tmp_path / "base" / ".tct" / "profile.md").is_file()
    view = await client.call("kb.profile", {"kb": kb})
    assert {"memo", "report"} <= {t["id"] for t in view["document_types"]}  # merged with generic
    assert view["body"].endswith("Our notes.")
    assert (await client.call("kb.log", {"kb": kb, "kinds": ["profile.saved"]}))["events"]

    for wire, reason in (
        ({"header": header, "digest": None}, "stale_digest"),  # the file exists now
        ({"header": {**header, "extends": "local"}, "digest": saved["digest"]}, None),
        ({"header": {**header, "unknown": 1}, "digest": saved["digest"]}, None),
    ):
        before = Layout(tmp_path / "base").profile_md.read_bytes()
        with pytest.raises(TctError) as caught:
            await client.call("profile.save", {"kb": kb, **wire})
        if reason:
            assert caught.value.data["reason"] == reason
        else:
            assert caught.value.code == ErrorCode.profile_validation
        assert Layout(tmp_path / "base").profile_md.read_bytes() == before
        if not reason:  # the check says what the save says, to a model too, and writes nothing
            draft = {"kb": kb, "header": wire["header"]}
            told = await client.engine.call("profile.check", draft, actor="mcp:test")
            assert not told["valid"] and told["errors"] == caught.value.data["errors"]
            assert Layout(tmp_path / "base").profile_md.read_bytes() == before


async def test_a_base_pins_its_language_and_a_model_cannot(
    client: InProcessClient, tmp_path: Path
) -> None:
    from telcontar.core.errors import ErrorCode, TctError

    (tmp_path / "base").mkdir()
    kb = await start(client, tmp_path / "base")
    assert (await client.call("kb.set_lang", {"kb": kb, "lang": "de"}))["lang"] == "de"
    assert (await client.call("kb.open", {"path": kb}))["lang"] == "de"
    assert 'lang = "de"' in (tmp_path / "base" / ".tct" / "kb.toml").read_text()
    assert (await client.call("kb.set_lang", {"kb": kb, "lang": None}))["lang"] is None
    assert "lang" not in (tmp_path / "base" / ".tct" / "kb.toml").read_text()
    with pytest.raises(TctError) as caught:
        await client.engine.call("kb.set_lang", {"kb": kb, "lang": "fr"}, actor="mcp:model")
    assert caught.value.code == ErrorCode.approval_required
