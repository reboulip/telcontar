"""``kb.status``: the shared status schema, its filters, its suggestions, and ``doc.get`` extras."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.commands.status import STATES, KbStatus
from telcontar.core.documents import ContentRepository
from telcontar.core.errors import ErrorCode, TctError
from tests.support.documents import field
from tests.support.scan import (
    base_of,
    build_tree,
    mutate_tree,
    open_client,
    scan_result,
    start,
)


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    """A base with ten documents in every state but ignored, after two scans."""
    base = tmp_path / "base"
    build_tree(base, 8)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    mutate_tree(base)
    await scan_result(client, kb_id)
    return kb_id


async def status(client: InProcessClient, kb: str, **params: Any) -> dict[str, Any]:
    return await client.call("kb.status", {"kb": kb, **params})


async def give(
    client: InProcessClient,
    kb: str,
    path: str,
    name: str,
    value: Any,
    source: str = "human",
    **b: Any,
) -> None:
    handle = base_of(client, kb)
    row = handle.state.query("SELECT content_id FROM documents WHERE path = ?", (path,))[0]
    cid = row["content_id"]
    with handle.records.batch():
        ContentRepository(handle.records, clock=handle.clock).set_field(
            cid, name, field(value, source, content=cid, **b)
        )
    handle.state.catch_up()


# -- shape ---------------------------------------------------------------------------------------


async def test_the_status_of_a_scanned_base(client: InProcessClient, kb: str) -> None:
    result = await status(client, kb)
    assert result["v"] == 1 and result["kb"]["profile"] == "generic"
    assert result["jobs"] == [] and result["last_scan"]["counts"]["new"] == 2
    assert result["documents"] == {"tracked": 10, "live": 9}  # the deleted file is missing
    assert result["files"] == {
        "new": 2, "unchanged": 4, "modified": 1, "moved": 2, "missing": 1, "ignored": 0,
        "duplicate": 2,
    }  # fmt: skip
    assert result["knowledge"]["levels"] == {"L0": 9, "L1": 0, "L2": 0, "L3": 0, "L4": 0}
    assert result["knowledge"]["markers"] == {
        "stale": 0,
        "failed": 0,
        "excluded": 0,
        "quarantined": 0,
        "trashed": 0,
    }
    assert result["filters"] == {"path": None, "state": [], "type": None}


async def test_the_result_validates_against_its_own_schema(
    client: InProcessClient, kb: str
) -> None:
    result = await status(client, kb)
    jsonschema.Draft202012Validator(KbStatus.model_json_schema()).validate(result)
    assert KbStatus.model_validate(result).model_dump(mode="json") == result


async def test_the_status_is_the_same_after_a_rebuild(client: InProcessClient, kb: str) -> None:
    await give(client, kb, "docs/file-4.txt", "title", "T")
    before = await status(client, kb)
    await client.call("kb.rebuild", {"kb": kb})
    assert await status(client, kb) == before


async def test_no_absolute_path_appears(client: InProcessClient, kb: str, tmp_path: Path) -> None:
    assert str(tmp_path) not in str(await status(client, kb))


# -- filters -------------------------------------------------------------------------------------


async def test_the_path_filter_is_a_folder_not_a_prefix(client: InProcessClient, kb: str) -> None:
    whole = (await status(client, kb))["documents"]["tracked"]
    docs = (await status(client, kb, path="docs"))["documents"]["tracked"]
    notes = (await status(client, kb, path="notes/"))["documents"]["tracked"]
    assert docs + notes == whole and docs and notes
    assert (await status(client, kb, path="doc"))["documents"]["tracked"] == 0
    assert (await status(client, kb, path="docs/file-1.txt"))["documents"]["tracked"] == 0
    assert (await status(client, kb, path=""))["documents"]["tracked"] == whole


async def test_a_path_outside_the_base_is_refused(client: InProcessClient, kb: str) -> None:
    for path in ("../x", "/etc", "docs/../.."):
        with pytest.raises(TctError) as caught:
            await status(client, kb, path=path)
        assert caught.value.code == ErrorCode.invalid_argument


async def test_state_values_match_any_and_every_value_is_checked(
    client: InProcessClient, kb: str
) -> None:
    assert (await status(client, kb, state=["new"]))["documents"]["tracked"] == 2
    assert (await status(client, kb, state=["new", "modified"]))["documents"]["tracked"] == 3
    assert (await status(client, kb, state=["duplicate"]))["documents"]["tracked"] == 2
    assert (await status(client, kb, state=["missing"]))["documents"]["live"] == 0
    assert (await status(client, kb, state=["L0"]))["documents"]["live"] == 9
    for bad in ("L5", "old", "NEW"):
        with pytest.raises(TctError) as caught:
            await status(client, kb, state=[bad])
        assert caught.value.code == ErrorCode.invalid_argument and "stale" in caught.value.hint
    assert set(STATES) >= {"new", "duplicate", "L0", "stale", "quarantined"}


async def test_filters_combine_with_and(client: InProcessClient, kb: str) -> None:
    both = await status(client, kb, path="docs", state=["new"])
    assert both["documents"]["tracked"] == 2  # brand-new.txt and copy-of-1.txt are in docs/
    assert (await status(client, kb, path="notes", state=["new"]))["documents"]["tracked"] == 0


async def test_the_type_filter_is_exact(client: InProcessClient, kb: str) -> None:
    await give(client, kb, "docs/file-4.txt", "type", "report")
    await give(client, kb, "notes/file-1.txt", "type", "other")
    only = await status(client, kb, type="report")
    assert only["documents"]["tracked"] == 1 and only["filters"]["type"] == "report"
    assert (await status(client, kb, type="repor"))["documents"]["tracked"] == 0


# -- knowledge and reliability -------------------------------------------------------------------


async def test_levels_markers_and_reliability(client: InProcessClient, kb: str) -> None:
    for name in ("title", "type", "summary"):
        await give(client, kb, "docs/file-4.txt", name, "report" if name == "type" else "x",
                   "fulltext", confidence=0.5, profile_version=1)  # fmt: skip
    result = await status(client, kb)
    assert result["knowledge"]["levels"]["L3"] == 1 and result["knowledge"]["levels"]["L0"] == 8
    assert result["knowledge"]["markers"]["stale"] == 0
    only = await status(client, kb, state=["L3"])
    assert only["reliability"]["base"] == round(0.9 * 0.5, 4)  # every required value, same score
    assert only["reliability"]["by_type"][0]["key"] == "report"
    assert only["reliability"]["by_field"]["title"] == 0.45  # 0.9 weight x 0.5 confidence
    assert result["reliability"]["by_field"]["title"] == round(0.45 / 9, 4)  # 8 required gaps


async def test_the_folders_count_the_knowledge_units(client: InProcessClient, kb: str) -> None:
    opened = base_of(client, kb)
    row = opened.state.query("SELECT content_id FROM documents WHERE path = 'docs/file-4.txt'")[0]
    for name, state in (("K1", "proposed"), ("K2", "validated"), ("K3", "rejected")):
        source = {"fragment": f"{row['content_id']}#p=1"}
        opened.records.upsert("ku", name, {"status": state, "provenance": source})
    folders = (await status(client, kb))["reliability"]["by_folder"]
    assert {b["key"]: b["units"] for b in folders} == {"docs": 2, "notes": 0}


async def test_a_value_made_under_an_older_field_version_is_stale(
    client: InProcessClient, kb: str
) -> None:
    await give(client, kb, "docs/file-4.txt", "title", "T", "fulltext", profile_version=0)
    await give(client, kb, "notes/file-1.txt", "title", "T", "fulltext", profile_version=None)
    result = await status(client, kb)
    assert result["knowledge"]["markers"]["stale"] == 1  # the None one came from the prequal side
    flagged = await status(client, kb, state=["stale"])
    assert flagged["documents"]["tracked"] == 1
    assert flagged["suggestions"][0]["text"].startswith("reproduce the 1 ")


async def test_a_failed_extraction_is_counted(client: InProcessClient, kb: str) -> None:
    handle = base_of(client, kb)
    cid = handle.state.query("SELECT content_id FROM documents WHERE path = 'docs/file-4.txt'")[0][
        0
    ]
    with handle.records.batch():
        ContentRepository(handle.records, clock=handle.clock).set_failed(cid, "corrupt")
    handle.state.catch_up()
    assert (await status(client, kb))["knowledge"]["markers"]["failed"] == 1
    assert (await status(client, kb, state=["failed"]))["documents"]["tracked"] == 1


# -- suggestions ---------------------------------------------------------------------------------


async def test_suggestions_name_only_commands_that_exist(client: InProcessClient, kb: str) -> None:
    suggestions = (await status(client, kb))["suggestions"]
    assert [s["text"] for s in suggestions] == [
        "analyse the 2 new documents",
        "review the 2 duplicates",
    ]
    assert [s["command"] for s in suggestions] == ["tct analyze", "tct duplicates"]
    for name in ("title", "type", "summary"):
        await give(client, kb, "docs/brand-new.txt", name, "x", "excerpt", profile_version=1)
    result = await status(client, kb)
    assert result["files"]["new"] == 2  # what the scan found does not change
    assert result["suggestions"][0]["text"] == "analyse the 1 new documents"
    from telcontar.cli.main import app

    names = {c.callback.__name__ for c in app.registered_commands if c.callback}
    for item in suggestions:
        if item["command"]:
            assert item["command"].split()[1] in names


async def test_a_quiet_base_has_no_suggestion(client: InProcessClient, tmp_path: Path) -> None:
    base = tmp_path / "quiet"
    build_tree(base, 2)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    await scan_result(client, kb_id)  # nothing changed: nothing is new any more
    assert (await status(client, kb_id))["suggestions"] == []


async def test_a_base_never_scanned(client: InProcessClient, tmp_path: Path) -> None:
    base = tmp_path / "fresh"
    base.mkdir()
    kb_id = await start(client, base)
    result = await status(client, kb_id)
    assert result["last_scan"] is None and result["documents"] == {"tracked": 0, "live": 0}
    assert result["reliability"]["base"] is None


async def test_the_arguments_are_checked(client: InProcessClient, kb: str) -> None:
    with pytest.raises(TctError) as caught:
        await status(client, kb, surprise=1)
    assert caught.value.code == ErrorCode.invalid_argument


# -- doc.get -------------------------------------------------------------------------------------


async def test_doc_get_shows_stale_reasons_and_reliability_per_field(
    client: InProcessClient, kb: str
) -> None:
    await give(
        client, kb, "docs/file-4.txt", "title", "T", "fulltext", confidence=0.5, profile_version=0
    )
    await give(client, kb, "docs/file-4.txt", "summary", "S", "human", profile_version=1)
    shown = await client.call("doc.get", {"kb": kb, "doc": "docs/file-4.txt"})
    assert shown["fields"]["title"]["stale"] == ["profile"]
    assert shown["fields"]["title"]["reliability"] == 0.45
    assert (
        shown["fields"]["summary"]["stale"] == []
        and shown["fields"]["summary"]["reliability"] == 1.0
    )
