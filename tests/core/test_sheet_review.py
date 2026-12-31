"""BL52: the user accepts the sections of the identity sheet, or says what to write again."""

from __future__ import annotations

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.errors import TctError
from tests.core.test_commands_discovery import (  # noqa: F401 (fixtures)
    client,
    kb,
    root_of,
    sample,
    save,
    section,
)


async def test_a_section_is_accepted_or_written_again_after_a_comment(
    client: InProcessClient,  # noqa: F811
    kb: str,  # noqa: F811
) -> None:
    first = await sample(client, kb)
    texts = [section("purpose", "## Purpose\nRun it."), section("careful", "## Careful\nThings.")]
    await save(client, kb, first["session_id"], sections=[*texts, section("naming", "")])
    rows = (await client.call("sheet.review", {"kb": kb}))["rows"]
    assert [(r["name"], r["decided"]) for r in rows] == [("purpose", None), ("careful", None)]

    purpose, careful = ({"name": r["name"], "text": r["text"]} for r in rows)
    wire = {"kb": kb, "decisions": [purpose, {**careful, "comment": "Which things?"}]}
    with pytest.raises(TctError):  # never the model
        await client.engine.call("sheet.decide", wire, actor="mcp:test")
    done = await client.call("sheet.decide", wire)
    assert (done["saved"], done["dropped"]) == (2, [])
    readme = (root_of(client, kb) / "README.md").read_text("utf-8")
    assert "section purpose -->" in readme and "section careful unconfirmed -->" in readme
    assert "Which things?" not in readme and "naming" not in readme

    # the model finds the comment, and writes that section again; the accepted one stays
    asked = await sample(client, kb)
    assert asked["comments"] == [{"name": "careful", "comment": "Which things?"}]
    again = [section("purpose", "Mine."), section("careful", "## Careful\nThe drafts in /old.")]
    saved = await save(client, kb, asked["session_id"], sections=again)
    assert saved["dropped"] == ["purpose"]
    rows = (await client.call("sheet.review", {"kb": kb}))["rows"]
    assert [(r["decided"], r["comment"]) for r in rows] == [("confirmed", ""), (None, "")]

    # the user accepts the words they read, not those written since
    late = await client.call("sheet.decide", {"kb": kb, "decisions": [careful]})
    assert (late["saved"], late["dropped"]) == (0, ["careful"])
