"""``kb.analyze`` and ``worklist.next``: the preparation of an analysis, with no model involved."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from telcontar.core.analysis import stages
from telcontar.core.client import InProcessClient
from telcontar.core.commands import analyze as analyze_command
from telcontar.core.errors import TctError
from telcontar.core.inference.routing import Route
from telcontar.core.safety import pii
from telcontar.core.userconfig import UserConfig
from tests.support.clock import FakeClock
from tests.support.scan import Crash, base_of, open_client, put, scan_result, start

MODEL = "mcp:test"
REQUIRED = ["title", "type", "summary"]  # the required fields of the default `generic` profile
TYPE = "report"
PARAGRAPH = " ".join(f"word{i}" for i in range(45))


def field(
    value: Any, source: str = "excerpt", producer: str = "m / tct-analyse-document@1"
) -> dict:
    return {"value": value, "source": source, "confidence": 0.8, "producer": producer}


def all_fields(source: str = "excerpt", producer: str = "m / tct-analyse-document@1") -> dict:
    values = {"title": "T", "type": TYPE, "summary": "S"}
    return {name: field(value, source, producer) for name, value in values.items()}


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def client(tct_home: Path, clock: FakeClock) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home, clock) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    base = tmp_path / "base"
    for number in range(3):
        put(base, f"docs/file-{number}.txt", f"{PARAGRAPH} file {number}")
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


async def prepare(
    client: InProcessClient, kb: str, actor: str = MODEL, **params: Any
) -> dict[str, Any]:
    started = await client.engine.call("kb.analyze", {"kb": kb, **params}, actor=actor)
    status = await client.job_wait(started["job_id"], 60)
    assert status["state"] == "succeeded", status["error"]
    result: dict[str, Any] = status["result"]
    return result


async def next_batch(client: InProcessClient, kb: str, worklist_id: str) -> dict[str, Any]:
    return await client.engine.call(
        "worklist.next", {"kb": kb, "worklist_id": worklist_id}, actor=MODEL
    )


async def write_all(
    client: InProcessClient, kb: str, batch: dict[str, Any], source: str = "excerpt"
) -> None:
    for item in batch["items"]:
        await client.engine.call(
            "doc.set_metadata",
            {"kb": kb, "doc": item["doc_id"], "fields": all_fields(source)},
            actor=MODEL,
        )


async def test_a_worklist_names_the_fragments_to_read_and_the_fields_to_write(
    client: InProcessClient, kb: str
) -> None:
    result = await prepare(client, kb)
    assert (
        result["items"] == 3
        and result["batches"] == 1
        and result["schema_ref"] == "tct://kb/profile"
    )
    assert result["counts"] == {"current": 0, "blocked": 0, "skipped": 0, "failed": 0}
    assert result["estimate"]["total_tokens"] > 0 and result["estimate"]["price_usd"] is None
    batch = await next_batch(client, kb, result["worklist_id"])
    assert (
        batch["source"] == "excerpt" and batch["producer"] == "<model id> / tct-analyse-document@1"
    )
    assert [i["path"] for i in batch["items"]] == [f"docs/file-{n}.txt" for n in range(3)]
    item = batch["items"][0]
    assert item["fields"] == REQUIRED and item["previous"] == {}
    assert item["fragments"][0]["fragment_id"].endswith("#" + item["fragments"][0]["locator"])


async def test_written_fields_make_a_document_current_at_that_depth_only(
    client: InProcessClient, kb: str
) -> None:
    first = await prepare(client, kb)
    batch = await next_batch(client, kb, first["worklist_id"])
    assert batch["graph_step"] is None  # graph writes belong to L3 only
    await write_all(client, kb, batch)
    assert (await next_batch(client, kb, first["worklist_id"]))["items"] == []
    again = await prepare(client, kb)
    assert again["items"] == 0 and again["counts"]["current"] == 3
    deeper = await prepare(client, kb, depth="L3")  # an excerpt is not the whole text
    assert deeper["items"] == 3
    batch = await next_batch(client, kb, deeper["worklist_id"])
    assert batch["source"] == "fulltext" and "ku_upsert" in batch["graph_step"]
    assert batch["items"][0]["previous"]["title"] == "T"
    await write_all(client, kb, batch, "fulltext")
    assert (await prepare(client, kb, depth="L3"))["counts"]["current"] == 3


async def read(
    client: InProcessClient, kb: str, item: dict[str, Any], actor: str = MODEL, **more: Any
) -> dict[str, Any]:
    wanted = {"fragments": [f["fragment_id"] for f in item["fragments"]], **more}
    wire = {"kb": kb, "doc": item["doc_id"], **wanted}
    return await client.engine.call("doc.text", wire, actor=actor)


async def test_an_item_is_read_twice_then_skipped(client: InProcessClient, kb: str) -> None:
    wid = (await prepare(client, kb))["worklist_id"]
    for _ in range(2):
        batch = await next_batch(client, kb, wid)
        assert len(batch["items"]) == 3  # nothing was written
        for item in batch["items"][:2]:
            await read(client, kb, item)
            await read(client, kb, item)  # a second page, or the same one: one offer still
        await read(client, kb, batch["items"][2], actor="cli")  # a person's reading does not count
    assert (await next_batch(client, kb, wid))["items"] == []  # the bound of one worklist
    later = await prepare(client, kb)
    assert later["items"] == 1 and later["counts"]["skipped"] == 2


async def test_batches_nobody_read_lose_no_document(client: InProcessClient, kb: str) -> None:
    worklists = [(await prepare(client, kb))["worklist_id"] for _ in range(3)]
    for wid in worklists:  # served and left, three times over
        await next_batch(client, kb, wid)
        batch = await next_batch(client, kb, wid)
    assert (await prepare(client, kb))["items"] == 3
    await read(client, kb, batch["items"][0])  # three worklists wait for this text: one reading
    counts = base_of(client, kb).state.query("SELECT count FROM offer")
    assert [row["count"] for row in counts] == [1]
    assert (await prepare(client, kb))["items"] == 3


async def test_a_blocked_reading_uses_no_offer(client: InProcessClient, kb: str) -> None:
    batch = await next_batch(client, kb, (await prepare(client, kb))["worklist_id"])
    client.engine.config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    with pytest.raises(TctError):
        await read(client, kb, batch["items"][0])
    assert not base_of(client, kb).state.query("SELECT * FROM offer")


async def test_a_batch_holds_whole_items_up_to_the_token_budget(
    client: InProcessClient, kb: str
) -> None:
    result = await prepare(client, kb, batch_tokens=1000)
    handle = base_of(client, kb)
    rows = handle.state.query("SELECT tokens FROM worklist_item ORDER BY seq")
    assert result["items"] == 3 and all(r["tokens"] > 0 for r in rows)
    blocks = sum(r["tokens"] for r in rows)
    assert result["batches"] == -(-blocks // 1000)
    first = await next_batch(client, kb, result["worklist_id"])
    assert first["tokens"] <= max(1000, rows[0]["tokens"])


async def test_identical_files_give_one_item(
    client: InProcessClient, kb: str, tmp_path: Path
) -> None:
    put(tmp_path / "base", "docs/copy.txt", f"{PARAGRAPH} file 0")
    await scan_result(client, kb)
    result = await prepare(client, kb)
    assert result["items"] == 3 and result["counts"]["duplicate"] == 1


async def test_an_unknown_worklist_is_refused(client: InProcessClient, kb: str) -> None:
    with pytest.raises(Exception) as caught:
        await next_batch(client, kb, "wl-nope")
    assert "invalid_argument" in str(caught.value) or "no worklist" in str(caught.value)


async def test_an_edited_text_offers_only_its_changed_fragment(
    client: InProcessClient, kb: str, tmp_path: Path
) -> None:
    root = base_of(client, kb).root
    blocks = [f"# Part {n}\n\n" + PARAGRAPH for n in range(3)]
    put(root, "big.md", "\n\n".join(blocks))
    await scan_result(client, kb)
    sel = {"docs": ["big.md"]}
    result = await prepare(client, kb, depth="L3", selection=sel)
    batch = await next_batch(client, kb, result["worklist_id"])
    (item,) = batch["items"]
    assert len(item["fragments"]) == 3
    await write_all(client, kb, batch, "fulltext")
    await next_batch(client, kb, result["worklist_id"])  # the item is done: its fragments are read
    blocks[2] += " revised"
    put(root, "big.md", "\n\n".join(blocks), mtime=1_500_000_100)
    await scan_result(client, kb)
    again = await prepare(client, kb, depth="L3", selection=sel)
    (changed,) = (await next_batch(client, kb, again["worklist_id"]))["items"]
    assert [f["locator"] for f in changed["fragments"]] == [item["fragments"][2]["locator"]]


async def test_local_only_mode_leaves_out_what_a_runtime_may_not_read(
    client: InProcessClient, kb: str
) -> None:
    client.engine.config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    blocked = await prepare(client, kb)
    assert blocked["items"] == 0 and blocked["counts"]["blocked"] == 3
    assert base_of(client, kb).state.query("SELECT COUNT(*) FROM egress")[0][0] == 0  # no row
    local = await prepare(client, kb, actor="cli")
    assert local["items"] == 3


async def test_a_run_above_the_cap_is_refused_with_its_estimate(
    client: InProcessClient, kb: str
) -> None:
    handle = base_of(client, kb)
    handle.settings = replace(handle.settings, cap_tokens=10)
    started = await client.engine.call("kb.analyze", {"kb": kb}, actor=MODEL)
    status = await client.job_wait(started["job_id"], 60)
    assert status["state"] == "failed" and status["error"]["code"] == "budget_exceeded"
    assert "cap is 10" in status["error"]["message"]


async def test_a_read_only_selection_by_path_prefix_and_docs(
    client: InProcessClient, kb: str
) -> None:
    assert (await prepare(client, kb, selection={"path_prefix": "nothing/"}))["items"] == 0
    assert (await prepare(client, kb, selection={"docs": ["docs/file-1.txt"]}))["items"] == 1


async def test_reproduce_by_selects_the_fields_of_one_producer_and_ignores_read_once(
    client: InProcessClient, kb: str, clock: FakeClock
) -> None:
    first = await prepare(client, kb)
    batch = await next_batch(client, kb, first["worklist_id"])
    await write_all(client, kb, batch)
    await next_batch(client, kb, first["worklist_id"])
    nothing = await prepare(client, kb, selection={"reproduce_by": "other / *"})
    assert nothing["items"] == 0
    clock.advance(minutes=1)
    redo = await prepare(client, kb, selection={"reproduce_by": "M / tct-analyse-document@*"})
    assert redo["items"] == 3  # current and read already: produced again on request
    batch = await next_batch(client, kb, redo["worklist_id"])
    assert sorted(batch["items"][0]["fields"]) == sorted(REQUIRED)
    clock.advance(minutes=1)
    for item in batch[
        "items"
    ]:  # a value that did not change is not rewritten, so it keeps its time
        fields = {n: {**f, "value": "again"} for n, f in all_fields().items() if n != "type"}
        write = {"kb": kb, "doc": item["doc_id"], "fields": fields}
        await client.engine.call("doc.set_metadata", write, actor=MODEL)
    served = await next_batch(client, kb, redo["worklist_id"])
    assert [i["fields"] for i in served["items"]] == [["type"]] * 3  # the type is still the old one


class FakeEntities:
    def __init__(self) -> None:
        self.windows: list[int] = []

    def extract(self, text: str, max_windows: int = 12) -> list[Any]:
        self.windows.append(max_windows)
        return [
            SimpleNamespace(kind="person", start=0, end=5, score=0.9),
            SimpleNamespace(kind="organisation", start=6, end=9, score=0.9),
        ]


class FakeClassifier:
    def classify(self, text: str, task: str, labels: list[str]) -> list[float]:
        return [5.0 if label == TYPE else 0.0 for label in labels]


def route_locally(monkeypatch: pytest.MonkeyPatch, *tasks: str) -> None:
    def fake(task: str, config: Any, home: Any) -> Route:
        if task in tasks:
            return Route(task=task, where="local", model="gliner25-multi-int4")
        return Route(task=task, where="runtime")

    monkeypatch.setattr(stages, "route", fake)


async def test_the_person_stage_reads_the_whole_text_and_writes_the_sidecar(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    extractor = FakeEntities()
    monkeypatch.setattr(stages, "ENTITIES_FACTORY", lambda home, key: extractor)
    route_locally(monkeypatch, "entities")
    result = await prepare(client, kb)
    assert extractor.windows and min(extractor.windows) > 10**6  # no window limit
    assert result["local_cpu_minutes"] > 0 and result["warnings"] == []
    handle = base_of(client, kb)
    content_id = handle.state.query("SELECT content_id FROM documents ORDER BY doc_id")[0][0]
    digest = content_id.removeprefix("sha256:")
    sidecar = handle.local_dir / "cache" / "text" / digest[:2] / f"{digest}.pii.json"
    assert [(s.start, s.end) for s in pii.load_person_spans(sidecar) or []] == [(0, 5)]
    ledger = handle.state.query("SELECT operation, model FROM ledger")
    assert {(r["operation"], r["model"]) for r in ledger} == {
        ("analyze.entities", "gliner25-multi-int4")
    }
    before = len(extractor.windows)
    await prepare(client, kb)
    assert len(extractor.windows) == before  # the sidecar is there: the model does not run again


async def test_a_model_that_is_not_installed_falls_back_to_the_runtime_with_a_warning(
    client: InProcessClient, kb: str
) -> None:
    result = await prepare(client, kb)  # the default routing says local; no weights in tests
    assert any("entities routed local" in w for w in result["warnings"])
    assert result["local_cpu_minutes"] == 0 and result["items"] == 3


async def test_the_opt_in_classifier_writes_the_type_and_shows_its_origin(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stages, "CLASSIFIER_FACTORY", lambda home, key: FakeClassifier())
    route_locally(monkeypatch, "classify")
    result = await prepare(client, kb)
    assert any("classified by tier 0" in w for w in result["warnings"])
    batch = await next_batch(client, kb, result["worklist_id"])
    assert batch["items"][0]["fields"] == ["title", "summary"]  # the type is there
    detail = await client.call("doc.get", {"kb": kb, "doc": "docs/file-0.txt"})
    assert detail["fields"]["type"]["value"] == TYPE
    assert detail["fields"]["type"]["source"] == "local_classifier"


@pytest.mark.parametrize("settings", [{}, {"depth": "L3"}], ids=["same", "other"])
async def test_a_killed_job_resumes_under_the_same_id_to_the_same_worklist(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: dict[str, Any]
) -> None:
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    base = tmp_path / "base"
    for number in range(5):
        put(base, f"docs/file-{number}.txt", f"{PARAGRAPH} file {number}")
    original = analyze_command._prepare  # pyright: ignore[reportPrivateUsage]
    calls = {"n": 0}

    def crashing(*args: Any) -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise Crash
        original(*args)

    async with open_client(tct_home) as client:
        kb = await start(client, base)
        await scan_result(client, kb)
        whole = await prepare(client, kb, selection={"docs": ["docs/file-0.txt"]})
        assert whole["items"] == 1
        monkeypatch.setattr(analyze_command, "_prepare", crashing)
        killed = (await client.engine.call("kb.analyze", {"kb": kb}, actor=MODEL))["job_id"]
        assert client.engine.jobs.join(killed, timeout=30)
        assert client.engine.jobs.status(killed)["state"] == "running"  # a crash records nothing
        await client.aclose()
    monkeypatch.setattr(analyze_command, "_prepare", original)
    async with open_client(tct_home) as restarted:
        await restarted.open_kb(base)
        assert (await restarted.job_status(killed))["state"] == "interrupted"
        resumed = await restarted.engine.call("kb.analyze", {"kb": kb, **settings}, actor=MODEL)
        if settings:  # other settings: the interrupted job is replaced, not resumed under them
            assert resumed["job_id"] != killed
            assert (await restarted.job_status(killed))["state"] == "failed"
            status = await restarted.job_wait(resumed["job_id"], 60)
            assert status["state"] == "succeeded" and status["result"]["depth"] == "L3"
            return
        assert resumed["job_id"] == killed
        status = await restarted.job_wait(killed, 60)
        assert status["state"] == "succeeded", status["error"]
        assert status["result"]["items"] == 5 and status["result"]["worklist_id"] == f"wl-{killed}"
        seqs = [r["seq"] for r in base_of(restarted, kb).state.query(
            "SELECT seq FROM worklist_item WHERE worklist_id = ?", (f"wl-{killed}",))]  # fmt: skip
        assert sorted(seqs) == [0, 1, 2, 3, 4]  # no document twice


async def test_an_analysis_does_not_start_while_a_scan_runs(
    client: InProcessClient, kb: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support.scan import install

    reached, release = threading.Event(), threading.Event()

    def hold(point: str) -> None:
        if point == "walk_done":
            reached.set()
            assert release.wait(30)

    install(monkeypatch, hook=hold)
    scan_job = (await client.call("kb.scan", {"kb": kb}))["job_id"]
    assert reached.wait(30)
    try:
        with pytest.raises(Exception) as caught:
            await client.engine.call("kb.analyze", {"kb": kb}, actor=MODEL)
        assert "job_running" in str(caught.value) or "scan job is running" in str(caught.value)
    finally:
        release.set()
        await client.job_wait(scan_job, 60)


def test_a_value_that_outranks_the_reading_is_not_asked_for_again() -> None:
    from telcontar.core.analysis.worklist import wanted_fields
    from telcontar.core.profiles import load_profile
    from telcontar.core.provenance import Basis

    profile = load_profile("generic")
    content = "sha256:" + "0" * 64

    def row(name: str, source: str, value: str) -> dict[str, Any]:
        basis = Basis(content_id=content, profile_version=None)
        return {"source": source, "value_json": f'"{value}"', "basis_json": basis.model_dump_json()}

    merged = {
        "title": row("title", "embedded", "T"),  # 0.8: an excerpt reading (0.7) cannot replace it
        "type": row("type", "path", TYPE),  # 0.4: a reading can
        "summary": row("summary", "excerpt", "S"),
    }
    assert wanted_fields(profile, "L2", merged, content) == ["type"]
    assert wanted_fields(profile, "L3", merged, content) == ["title", "type", "summary"]
    # G3 R-06: once nothing is wanted at L2, the document's level says L2 too (not L1).
    from telcontar.core.state.knowledge import doc_level

    merged["type"] = row("type", "excerpt", TYPE)
    assert wanted_fields(profile, "L2", merged, content) == []
    assert doc_level("L1", profile.required_fields(), merged) == "L2"
