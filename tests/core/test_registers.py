from pathlib import Path
from typing import Any

import pytest

from telcontar.core import registers
from telcontar.core.client import InProcessClient
from telcontar.core.errors import TctError
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path):
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    put(tmp_path / "base", "in/note.txt", "We decide to keep the plan.")
    kb_id = await start(client, tmp_path / "base")
    await scan_result(client, kb_id)
    return kb_id


def outcomes(result: dict[str, Any]) -> list[str]:
    return [item["outcome"] for item in result["files"]]


async def test_an_export_is_repeatable_and_never_overwrites_a_hand_edit(
    client: InProcessClient, kb: str
) -> None:
    first = await client.call("kb.export", {"kb": kb, "registers": ["index", "decisions"]})
    assert outcomes(first) == ["created", "created"]
    root = base_of(client, kb).root
    index = root / ".tct/notes/registers/INDEX.md"
    assert "in/note.txt" in index.read_text("utf-8")
    again = await client.call("kb.export", {"kb": kb, "registers": ["index"]})
    assert outcomes(again) == ["unchanged"]
    index.write_text("my own words", "utf-8")
    after = await client.call("kb.export", {"kb": kb, "registers": ["index"]})
    assert outcomes(after) == ["edited"] and index.read_text("utf-8") == "my own words"
    found = await client.call("kb.search", {"kb": kb, "query": "Index"})
    assert "registers" not in str(found)  # a register is not searched as a note


async def test_text_from_a_document_cannot_break_out_of_a_register(
    client: InProcessClient, kb: str
) -> None:
    records = base_of(client, kb).records
    records.upsert(
        "ku",
        "K1",
        {
            "type": "decision",
            "statement": "keep | it\n# title ![x](http://evil/p.png) <img>",
            "provenance": {"fragment": "sha256:0#0"},
        },
    )
    text = registers.render_decisions(base_of(client, kb), "en")
    [row] = [line for line in text.splitlines() if "keep" in line]
    assert "keep \\| it # title !\\[x](" in row and "<img>" not in row


async def test_another_folder_goes_through_a_plan(client: InProcessClient, kb: str) -> None:
    made = await client.call("kb.export", {"kb": kb, "registers": ["index"], "folder": "out"})
    assert outcomes(made) == ["planned"]
    root = base_of(client, kb).root
    assert not (root / "out").exists()
    wire = {"kb": kb, "plan_id": made["plan_id"]}
    shown = await client.call("plan.preview", wire)
    apply = {**wire, "confirm_token": shown["confirm_token"]}
    await client.call("plan.approve", apply)
    job = await client.call("plan.apply", apply)
    await client.job_wait(job["job_id"])
    assert "in/note.txt" in (root / "out/INDEX.md").read_text("utf-8")
    (root / "out/INDEX.md").write_text("my own words", "utf-8")
    again = await client.call("kb.export", {"kb": kb, "registers": ["index"], "folder": "out"})
    assert outcomes(again) == ["edited"] and again["plan_id"] is None
    for folder in (".tct/notes", "../up", "/abs"):
        with pytest.raises(TctError):
            await client.call("kb.export", {"kb": kb, "folder": folder})


async def test_a_refresh_completes_what_was_exported_and_names_the_rest(
    client: InProcessClient, kb: str
) -> None:
    async def refresh() -> dict[str, tuple[str, int]]:
        done = await client.call("kb.export", {"kb": kb, "refresh": True})
        assert done["plan_id"] is None
        return {item["path"]: (item["outcome"], item["added"]) for item in done["files"]}

    assert await refresh() == {}  # nothing was exported: nothing to complete
    base = base_of(client, kb)
    ours = ".tct/notes/registers"
    await client.call("kb.export", {"kb": kb, "registers": ["decisions", "chronology", "index"]})
    made = await client.call("kb.export", {"kb": kb, "registers": ["decisions"], "folder": "out"})
    shown = await client.call("plan.preview", {"kb": kb, "plan_id": made["plan_id"]})
    apply = {"kb": kb, "plan_id": made["plan_id"], "confirm_token": shown["confirm_token"]}
    await client.call("plan.approve", apply)
    await client.job_wait((await client.call("plan.apply", apply))["job_id"])
    chronology = base.root / ours / "chronology.md"
    chronology.write_text(chronology.read_text("utf-8") + "\nmy own words\n", "utf-8")

    unit = {"type": "decision", "statement": "Buy the boat", "date": "2026-05-01"}
    base.records.upsert("ku", "K1", {**unit, "provenance": {"fragment": "sha256:0#0"}})
    found = await refresh()
    assert found[f"{ours}/decisions.md"][0] == "updated" and found[f"{ours}/decisions.md"][1] >= 1
    assert found[f"{ours}/chronology.md"][0] == "edited" and found[f"{ours}/chronology.md"][1] >= 1
    assert found["out/decisions.md"][0] == "outdated"
    assert "Buy the boat" in (base.root / ours / "decisions.md").read_text("utf-8")
    assert "Buy the boat" not in (base.root / "out/decisions.md").read_text("utf-8")
    assert "Buy the boat" not in chronology.read_text("utf-8")
    assert (await refresh())[f"{ours}/decisions.md"] == ("unchanged", 0)
    with pytest.raises(TctError):
        await client.call("kb.export", {"kb": kb, "refresh": True, "folder": "out"})
