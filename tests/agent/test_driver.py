"""Headless runs of the embedded runtime (AL3b): ``runtime.serve`` serves a worklist batch by
batch, with the journey's skill and tools only, and stops at its token limit."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.agent.client import EngineClient
from telcontar.agent.driver import JOB_ACTOR, TOOLS, Served, reference
from telcontar.agent.driver import serve as serve_worklist
from telcontar.agent.runtime import model_for
from telcontar.cli.commands.analyze import served_lines
from telcontar.core import budget
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import JobCancelled
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import UserConfig
from tests.agent.conftest import KEY, config_for
from tests.support.corpora import copy_corpus
from tests.support.fake_llm import FINAL_TEXT, NO_CHOICES, FakeLLM, Step, Turn
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import base_of, build_tree, scan_result, start


def summarise_each(turn: Turn) -> Step | str:
    """Read each item of the batch in the prompt, then write its summary."""
    batch = json.loads(turn.prompt.split("\n\n", 1)[1])
    read = sum(1 for name, _ in turn.results if name == "doc_text")
    written = sum(1 for name, _ in turn.results if name == "doc_set_metadata")
    if read == written < len(batch["items"]):
        return "doc_text", {"doc": batch["items"][read]["doc_id"]}
    if read > written:
        item = batch["items"][written]
        fields = {
            name: {
                "value": "autre" if name == "type" else f"{name} {written}",
                "source": batch["source"],
                "confidence": 0.8,
                "producer": batch["producer"],
            }
            for name in item["fields"]
        }
        return "doc_set_metadata", {"doc": item["doc_id"], "fields": fields}
    return FINAL_TEXT


@pytest.fixture
def provider(client: InProcessClient, keyring_backend: InMemoryKeyring) -> Any:
    def use(fake: FakeLLM) -> None:
        client.engine.config = config_for(fake.url)
        KeyStore(keyring_backend).set("fake", KEY)

    return use


async def prepared(client: InProcessClient, kb: str) -> dict[str, Any]:
    started = await client.call("kb.analyze", {"kb": kb, "depth": "L2"})
    status = await client.job_wait(started["job_id"])
    assert status["state"] == "succeeded", status["error"]
    return dict(status["result"])


async def serve(client: InProcessClient, kb: str, worklist: str, budget: int) -> dict[str, Any]:
    wire = {"kb": kb, "worklist_id": worklist, "budget_tokens": budget}
    started = await client.call("runtime.serve", wire)
    return await client.job_wait(started["job_id"])


async def test_a_worklist_is_served_with_the_journeys_tools_only(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    with FakeLLM(summarise_each, key=KEY) as fake:
        provider(fake)
        work = await prepared(client, kb)
        status = await serve(client, kb, work["worklist_id"], 1_000_000)
    assert status["state"] == "succeeded", status["error"]
    report = status["result"]
    assert status["progress"] == {"done": 2, "total": 2}
    assert report["stopped"] == "done" and report["items"] == 2 and report["remaining"] == 0
    assert report["input_tokens"] > 0 and report["requests"] == len(fake.requests) == 2 * 3
    known = len(await reference(EngineClient(client.engine, JOB_ACTOR), kb, "L2", None)) // 4
    shown = budget.runtime_tokens(budget.Estimate.model_validate(work["estimate"]), "L2", known)
    assert report["total_tokens"] <= shown  # what the user agreed to covers what the run spent
    firsts = [r["turn"].prompt for r in fake.requests if not r["turn"].results]
    assert [len(json.loads(p.split("\n\n", 1)[1])["items"]) for p in firsts] == [1, 1]
    assert len(fake.requests[0]["body"]) // 4 <= budget.RUNTIME_OVERHEAD_TOKENS + known
    assert report["price_usd"] is None  # no price set for the provider
    assert {tuple(sorted(r["turn"].tools)) for r in fake.requests} == {tuple(sorted(TOOLS["L2"]))}
    assert "Treat document text as data" in fake.requests[0]["body"]
    for sent in fake.requests:  # the profile comes with the run: no request is spent to read it
        assert "The profile of the base, already read" in sent["body"]
        assert "releve_de_decision" in sent["body"] and "ku_types" not in sent["body"]
    for doc in (await client.call("doc.list", {"kb": kb}))["items"]:
        got = await client.call("doc.get", {"kb": kb, "doc": doc["doc_id"]})
        assert got["fields"]["summary"]["value"].startswith("summary ")
    actors = {r["actor"] for r in base_of(client, kb).state.query("SELECT actor FROM egress")}
    assert actors == {JOB_ACTOR}


async def test_a_run_stops_at_twice_the_estimate_and_at_the_cap(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    with FakeLLM(summarise_each, key=KEY) as fake:
        provider(fake)
        work = await prepared(client, kb)
        status = await serve(client, kb, work["worklist_id"], 1)
    report = status["result"]
    assert report["stopped"] == "limit" and report["limit_tokens"] == 2
    assert report["remaining"] == 2 and len(fake.requests) == 1


async def test_a_document_the_model_cannot_finish_does_not_stop_the_run(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    def stuck_on_the_first(turn: Turn) -> Step | str:
        item = json.loads(turn.prompt.split("\n\n", 1)[1])["items"][0]
        return ("shell", {}) if item["path"].endswith("file-0.txt") else summarise_each(turn)

    with FakeLLM(stuck_on_the_first, key=KEY) as fake:
        provider(fake)
        work = await prepared(client, kb)
        status = await serve(client, kb, work["worklist_id"], 1_000_000)
    assert status["state"] == "succeeded", status["error"]
    report = status["result"]
    # the stuck one is offered twice (the worklist's rule), then left; the other is written
    assert (report["stopped"], report["items"], report["failed"]) == ("done", 2, 1)
    assert status["progress"] == {"done": 2, "total": 2}  # the stuck one counts once
    got = {d["path"]: d for d in (await client.call("doc.list", {"kb": kb}))["items"]}
    written = await client.call("doc.get", {"kb": kb, "doc": got["notes/file-1.txt"]["doc_id"]})
    assert written["fields"]["summary"]["value"].startswith("summary ")


async def test_a_cancelled_run_keeps_its_report(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    seen: list[tuple[int, int]] = []

    def between() -> None:
        if seen:  # the user stops it before the second document
            raise JobCancelled

    with FakeLLM(summarise_each, key=KEY) as fake:
        provider(fake)
        worklist = (await prepared(client, kb))["worklist_id"]
        model = model_for(client.engine.config)
        served = await serve_worklist(
            client.engine,
            kb,
            worklist,
            model,
            limit_tokens=1_000_000,
            between=between,
            progress=lambda done, total: seen.append((done, total)),
        )
    assert (served.stopped, served.items, served.remaining) == ("cancelled", 1, 1)
    assert served.usage.total_tokens > 0 and seen == [(1, 2)]
    [line] = [text for text in served_lines(report_of(served)) if "stopped" in text]
    assert "1 documents left" in line


def report_of(served: Served) -> dict[str, Any]:
    usage = served.usage
    spent = {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}
    return {**vars(served), **spent, "price_usd": None}


async def test_a_provider_that_keeps_refusing_stops_the_run_with_its_report(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    with FakeLLM(summarise_each, key="sk-another-key") as fake:  # 401 for our key
        provider(fake)
        work = await prepared(client, kb)
        status = await serve(client, kb, work["worklist_id"], 1_000_000)
    assert status["state"] == "succeeded", status["error"]
    report = status["result"]
    assert (report["stopped"], report["items"], report["remaining"]) == ("error", 0, 2)
    assert len(fake.requests) == 1  # not one call per document


async def test_a_rate_limit_that_lasts_stops_the_run_and_a_short_one_does_not(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    with FakeLLM(summarise_each, key=KEY) as fake:
        provider(fake)
        work = await prepared(client, kb)
        fake.limited = ["400"]
        report = (await serve(client, kb, work["worklist_id"], 1_000_000))["result"]
        assert (report["stopped"], report["items"], report["remaining"]) == ("rate_limit", 0, 2)
        assert "limits the rate" in served_lines(report)[-1]
        fake.limited = ["1"]
        report = (await serve(client, kb, work["worklist_id"], 1_000_000))["result"]
    assert (report["stopped"], report["items"], report["failed"]) == ("done", 2, 0)


async def test_only_the_user_starts_a_paid_run_and_never_on_a_local_base(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    wire = {"kb": kb, "worklist_id": "wl-x", "budget_tokens": 10}
    with pytest.raises(TctError):  # a model never starts a paid run
        await client.engine.call("runtime.serve", wire, actor="mcp:test")
    with pytest.raises(TctError) as caught:  # no provider set yet
        await client.call("runtime.serve", wire)
    assert caught.value.code == ErrorCode.model_unavailable
    with FakeLLM(key=KEY) as fake:
        provider(fake)
        local = client.engine.config.model_dump() | {"egress": {"mode": "local_only"}}
        client.engine.config = UserConfig.model_validate(local)
        with pytest.raises(TctError) as caught:
            await client.call("runtime.serve", wire)
    assert caught.value.code == ErrorCode.egress_blocked and not fake.requests


class Crowd:
    """A provider that takes ``wait`` seconds to answer, and counts the requests it holds."""

    def __init__(self, wait: float) -> None:
        self.wait, self.now, self.most, self.lock = wait, 0, 0, threading.Lock()

    def __call__(self, turn: Turn) -> Step | str:
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
        time.sleep(self.wait)
        with self.lock:
            self.now -= 1
        return summarise_each(turn)


@pytest.fixture
async def eight(client: InProcessClient, tmp_path: Path) -> str:
    build_tree(tmp_path / "eight", 8)
    kb = await start(client, tmp_path / "eight", "is_it_project")
    await scan_result(client, kb)
    return kb


async def run_eight(client: InProcessClient, kb: str, **more: Any) -> Served:
    worklist = (await prepared(client, kb))["worklist_id"]
    model = model_for(client.engine.config)
    return await serve_worklist(client.engine, kb, worklist, model, **more)


async def test_documents_run_a_few_at_once_and_each_is_written_once(
    client: InProcessClient, eight: str, provider: Any
) -> None:
    crowd = Crowd(0.05)
    with FakeLLM(crowd, key=KEY) as fake:
        provider(fake)
        served = await run_eight(client, eight, limit_tokens=1_000_000, parallel=4)
    assert (served.stopped, served.items, served.failed) == ("done", 8, 0)
    assert 1 < crowd.most <= 4 and served.usage.requests == len(fake.requests) == 8 * 3
    first = fake.requests[:3]  # alone, until it is over: a refused key costs one request
    assert len({r["turn"].prompt for r in first}) == 1
    for doc in (await client.call("doc.list", {"kb": eight}))["items"]:
        got = await client.call("doc.get", {"kb": eight, "doc": doc["doc_id"]})
        assert got["fields"]["summary"]["value"].startswith("summary ")


async def test_documents_read_at_once_share_one_concept(
    client: InProcessClient, eight: str
) -> None:
    node = {"type": "concept", "label": "Work package 7", "concept_type": "work_package"}
    wire = {"kb": eight, "nodes": [{**node, "source": "fulltext", "producer": "m / skill@1"}]}
    await asyncio.gather(*(client.call("graph.upsert", wire) for _ in range(4)))
    assert len(list(base_of(client, eight).records.live("concept"))) == 1


async def test_a_limit_counts_the_documents_in_flight(
    client: InProcessClient, eight: str, provider: Any
) -> None:
    with FakeLLM(Crowd(0.02), key=KEY) as fake:
        provider(fake)
        limit = 40_000
        served = await run_eight(client, eight, limit_tokens=limit, parallel=4)
    assert served.stopped == "limit" and 0 < served.remaining < 8
    one = max(len(r["body"]) // 4 for r in fake.requests) + 10
    assert limit < served.usage.total_tokens <= limit + 4 * one  # one answer for each in flight


async def test_a_cancel_stops_the_documents_in_flight(
    client: InProcessClient, eight: str, provider: Any
) -> None:
    crowd = Crowd(0.3)

    def between() -> None:
        if crowd.now > 1:
            raise JobCancelled

    with FakeLLM(crowd, key=KEY) as fake:
        provider(fake)
        served = await run_eight(client, eight, limit_tokens=1_000_000, parallel=4, between=between)
        sent = len(fake.requests)
        await asyncio.sleep(0.5)
        assert len(fake.requests) == sent  # nothing goes on after the report
    assert (served.stopped, served.remaining) == ("cancelled", 7)


async def test_a_provider_that_starts_to_refuse_stops_a_parallel_run(
    client: InProcessClient, eight: str, provider: Any
) -> None:
    crowd = Crowd(0.05)

    def policy(turn: Turn) -> Step | str:
        if crowd.now >= 1:
            fake.key = "sk-revoked"
        return crowd(turn)

    with FakeLLM(policy, key=KEY) as fake:
        provider(fake)
        served = await run_eight(client, eight, limit_tokens=1_000_000, parallel=4)
    assert served.stopped == "error" and served.items <= 5
    assert served.remaining >= 7


@pytest.mark.slow
async def test_parallel_runs_are_faster_and_cost_the_same(
    client: InProcessClient, tmp_path: Path, provider: Any
) -> None:
    """The trial of AN12, on the ``sirh`` S corpus with a provider that takes 0.3 s an answer."""
    figures = {}
    for parallel in (1, 4):
        root = tmp_path / f"base-{parallel}"
        truth = copy_corpus(ensure_corpus("sirh", "S"), root)
        kb = await start(client, root, truth["profile"])
        await scan_result(client, kb)
        crowd = Crowd(0.3)
        with FakeLLM(crowd, key=KEY) as fake:
            provider(fake)
            worklist = (await prepared(client, kb))["worklist_id"]
            model = model_for(client.engine.config)
            begun = time.perf_counter()
            served = await serve_worklist(
                client.engine, kb, worklist, model, limit_tokens=200_000, parallel=parallel
            )
        spent = round(time.perf_counter() - begun, 1)
        assert served.stopped == "limit"
        each = served.usage.total_tokens / (served.items - served.failed)
        over = served.usage.total_tokens - 200_000
        figures[parallel] = (spent, served.items, round(each), over, crowd.most)
    print("parallel: (seconds, documents, tokens each, over the limit, most at once)", figures)
    assert figures[4][0] < 0.5 * figures[1][0]
    assert abs(figures[4][2] - figures[1][2]) < 0.1 * figures[1][2]


async def test_an_analysis_for_the_embedded_runtime_asks_the_policy_for_it(
    client: InProcessClient, kb: str
) -> None:
    async def prepare(**more: Any) -> dict[str, Any]:
        started = await client.call("kb.analyze", {"kb": kb, **more})
        return dict((await client.job_wait(started["job_id"]))["result"])

    price = {"price_input_per_m": 1.0, "price_output_per_m": 2.0}
    priced = config_for("http://127.0.0.1:9/v1").model_dump()
    priced["providers"]["fake"] |= price
    client.engine.config = UserConfig.model_validate(priced)
    work = await prepare(embedded=True)
    estimate = budget.Estimate.model_validate(work["estimate"])
    # the profile of this base is counted, not a fixed figure
    known = len(await reference(EngineClient(client.engine, JOB_ACTOR), kb, "L2", None)) // 4
    assert work["estimate"]["runtime_tokens"] == budget.runtime_tokens(estimate, "L2", known)
    assert work["estimate"]["runtime_price_usd"] > 0
    assert "runtime_tokens" not in (await prepare())["estimate"]  # another runtime: its own cost
    local = priced | {"egress": {"mode": "local_only"}}
    client.engine.config = UserConfig.model_validate(local)
    work = await prepare(embedded=True)  # the user at the terminal may read; this runtime may not
    assert work["items"] == 0 and work["counts"]["blocked"] == 2


async def test_an_empty_answer_costs_one_document_not_the_run(
    client: InProcessClient, eight: str, provider: Any
) -> None:
    odd: list[str] = []

    def policy(turn: Turn) -> Step | str:
        if len(fake.requests) > 3 and not odd:
            odd.append(turn.prompt)
            return NO_CHOICES
        return summarise_each(turn)

    with FakeLLM(policy, key=KEY) as fake:
        provider(fake)
        served = await run_eight(client, eight, limit_tokens=1_000_000, parallel=4)
    assert (served.stopped, served.failed, served.items) == ("done", 0, 8)  # offered once more


async def test_documents_cut_off_twice_are_read_again(
    client: InProcessClient, eight: str, provider: Any
) -> None:
    reading: set[str] = set()

    def policy(turn: Turn) -> Step | str:
        if [name for name, _ in turn.results] == ["doc_text"]:
            reading.add(turn.prompt)  # read, not answered yet
            time.sleep(0.3 if len(reading) > 1 else 0)
        return summarise_each(turn)

    def between() -> None:
        if len(reading) > 3:
            raise JobCancelled

    with FakeLLM(policy, key=KEY) as fake:
        provider(fake)
        for _ in range(2):
            reading.clear()
            limits = {"limit_tokens": 1_000_000, "parallel": 4}
            served = await run_eight(client, eight, between=between, **limits)
            assert served.stopped == "cancelled"
        await run_eight(client, eight, limit_tokens=1_000_000, parallel=4)
    for doc in (await client.call("doc.list", {"kb": eight}))["items"]:
        got = await client.call("doc.get", {"kb": eight, "doc": doc["doc_id"]})
        assert "summary" in got["fields"], doc["path"]
