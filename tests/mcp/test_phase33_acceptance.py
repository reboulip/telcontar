"""Phase 33 acceptance (ROADMAP AH8): fragments, analysis, search and the limits around them.

The runtime is the scripted one (``ScriptedRuntime.analyse``: the loop of the ``tct-analyse-document``
skill with fixed values instead of a model), against a real ``tct mcp`` and a real daemon. Titles come
from the ground truth, so the search checks measure the index, not the scripted values.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from mcp import Client

from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from telcontar.daemon.client import DaemonClient
from tests.daemon.conftest import hard_kill
from tests.daemon.test_acceptance import BIG, _base
from tests.mcp.conftest import server_params
from tests.support.corpora import copy_corpus
from tests.support.scan import base_of, open_client, scan_result, start
from tests.support.scripted_runtime import ScriptedRuntime


class Base(NamedTuple):
    root: Path
    kb: str
    truth: dict[str, Any]


def has_text(doc: dict[str, Any]) -> bool:
    return bool(doc["has_text"]) and not doc["expected_failure"]


async def make_base(home: TctHome, tmp_path: Path, corpus: str, profile: str) -> Base:
    update_user_config(home, {"daemon": {"watch": False}})  # no scan behind our back
    root = tmp_path / corpus
    truth = copy_corpus(ensure_corpus(corpus, "S"), root)
    async with DaemonClient(home) as daemon:
        await daemon.call("kb.init", {"path": str(root), "profile": profile})
        kb = (await daemon.open_kb(root))["kb_id"]
        await daemon.job_wait((await daemon.call("kb.scan", {"kb": kb}))["job_id"], 120)
    return Base(root, kb, truth)


def egress_rows(home: TctHome, kb: str) -> list[tuple[str, str | None]]:
    """``(decision, fragment_id)`` of every egress row (read from the state of the base)."""
    uri = f"file:{home.kb_dir(kb) / 'state.db'}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return [(r[0], r[1]) for r in db.execute("SELECT decision, fragment_id FROM egress")]


def titles_of(truth: dict[str, Any]) -> dict[str, str]:
    return {d["path"]: d["title"] for d in truth["documents"] if has_text(d)}


# -- fragments -----------------------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.parametrize("corpus", ["sirh", "household", "labo"])
async def test_the_fragment_counts_match_the_manifest(
    tct_home: Path, tmp_path: Path, corpus: str
) -> None:
    root = tmp_path / corpus
    truth = copy_corpus(ensure_corpus(corpus, "S"), root)
    wrong = []
    async with open_client(tct_home) as client:
        kb = await start(client, root)
        await scan_result(client, kb)
        seen: set[str] = set()
        for doc in truth["documents"]:
            if not has_text(doc) or doc["content_id"] in seen:
                continue
            seen.add(doc["content_id"])
            if any(unit["words"] > 3000 for unit in doc["fragment_list"]):
                continue  # the fragmenter splits such a unit in parts, the generator does not
            read = await client.call(
                "doc.text", {"kb": kb, "doc": doc["path"], "max_chars": 200000}
            )
            if read["fragment_count"] != doc["fragments"]:
                wrong.append((doc["path"], doc["format"], read["fragment_count"], doc["fragments"]))
    assert seen and not wrong, wrong


# -- analysis ------------------------------------------------------------------------------------


async def test_sirh_goes_to_l3_and_a_second_run_offers_nothing_and_search_finds_the_titles(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    sirh = await make_base(daemon_home, tmp_path, "sirh", "is_it_project")
    titles = titles_of(sirh.truth)
    async with Client(server_params(daemon_home, cwd=sirh.root)) as client:
        runtime = ScriptedRuntime(client)
        first = await runtime.analyse("L3", titles=titles)
        result = first.result
        assert result["items"] > 100 and result["counts"]["blocked"] == 0
        assert {b["source"] for b in first.batches} == {"fulltext"}
        # an exact copy shares its content: it is done once the first one is written
        assert 0 < len(first.written) <= result["items"] and first.offered
        # a model that is not installed falls back to the runtime, and says so
        assert any("used the runtime" in w for w in result["warnings"]), result["warnings"]
        listed = (await runtime.data("doc_list", {"limit": 500}))["items"]
        written = set(first.written)
        assert {d["level"] for d in listed if d["path"] in written} == {"L3"}
        allowed = [r for r in egress_rows(daemon_home, sirh.kb) if r[0] == "allowed"]
        assert len(allowed) >= len(first.offered)  # every read fragment was logged
        # the same analysis again: nothing is offered, nothing is read
        again = await runtime.analyse("L3", titles=titles)
        assert again.result["items"] == 0 and again.offered == []
        served = result["items"] + result["counts"]["duplicate"]  # identical files: one item
        assert again.result["counts"]["current"] == served  # all of them, now current
        assert [r for r in egress_rows(daemon_home, sirh.kb) if r[0] == "allowed"] == allowed
        # five titles of the ground truth come back in the first five hits
        picks, seen = [], set()
        for doc in sirh.truth["documents"]:
            if has_text(doc) and doc["title"] not in seen and doc["content_id"] not in seen:
                seen |= {doc["title"], doc["content_id"]}
                picks.append(doc)
            if len(picks) == 5:
                break
        for doc in picks:
            hits = (await runtime.data("search", {"query": doc["title"], "limit": 5}))["hits"]
            assert doc["path"] in [h["path"] for h in hits], (doc["title"], hits)


async def test_household_goes_to_l2_on_an_excerpt(daemon_home: TctHome, tmp_path: Path) -> None:
    household = await make_base(daemon_home, tmp_path, "household", "personal_files")
    async with Client(server_params(daemon_home, cwd=household.root)) as client:
        runtime = ScriptedRuntime(client)
        run = await runtime.analyse("L2", titles=titles_of(household.truth))
        assert run.result["items"] > 100 and {b["source"] for b in run.batches} == {"excerpt"}
        required = {"title", "summary", "purpose", "type"}
        held = 0
        for path in dict.fromkeys(run.written):
            doc = await runtime.data("doc_get", {"doc": path})
            # MEC-05: an embedded value (0.8) outranks an excerpt reading (0.7), so it stays; it
            # counts as L2 (G3 R-06), so every written document reaches L2, as the worklist says
            if any(doc["fields"][n]["source"] == "embedded" for n in required & set(doc["fields"])):
                held += 1
            assert doc["level"] == "L2", path
        assert held > 0  # the corpus has embedded titles: the case is exercised
        assert (await runtime.analyse("L2")).offered == []  # nothing a reading could still improve
        deeper = await runtime.analyse("L3")  # a full reading outranks an embedded value (0.9)
        assert deeper.result["items"] > 0 and {b["source"] for b in deeper.batches} == {"fulltext"}
        assert (await runtime.analyse("L3")).offered == []


async def test_an_edited_slide_offers_one_fragment(daemon_home: TctHome, tmp_path: Path) -> None:
    from pptx import Presentation

    sirh = await make_base(daemon_home, tmp_path, "sirh", "is_it_project")
    docs = [d for d in sirh.truth["documents"] if d["format"] == "pptx" and has_text(d)]
    shared = {
        d["content_id"]
        for d in docs
        if sum(x["content_id"] == d["content_id"] for x in sirh.truth["documents"]) > 1
    }
    # a slide that is not poor, after one that is not poor: its own fragment
    chosen = next(
        (d, n)
        for d in docs
        if d["content_id"] not in shared
        for n, unit in enumerate(d["fragment_list"])
        if n > 0 and not unit["poor"] and not d["fragment_list"][n - 1]["poor"]
    )
    doc, number = chosen
    locator = doc["fragment_list"][number]["locator"]
    only = {"docs": [doc["path"]]}
    async with Client(server_params(daemon_home, cwd=sirh.root)) as client:
        runtime = ScriptedRuntime(client)
        first = await runtime.analyse("L3", selection=only)
        assert len(first.offered) == doc["fragments"]
        path = sirh.root / doc["path"]
        deck = Presentation(str(path))
        frame = next(
            shape.text_frame
            for shape in deck.slides[number].shapes
            if shape.has_text_frame and shape.text_frame.text.strip()
        )
        frame.paragraphs[-1].add_run().text = " This sentence was added after the first analysis."
        deck.save(str(path))
        os.utime(path, (1_900_000_000, 1_900_000_000))
        await runtime.wait((await runtime.data("kb_scan"))["job_id"])
        second = await runtime.analyse("L3", selection=only)
        assert [f.rsplit("#", 1)[1] for f in second.offered] == [locator]


# -- limits --------------------------------------------------------------------------------------


async def test_local_only_mode_blocks_every_fragment(daemon_home: TctHome, tmp_path: Path) -> None:
    update_user_config(daemon_home, {"egress": {"mode": "local_only"}})
    sirh = await make_base(daemon_home, tmp_path, "sirh", "is_it_project")
    async with Client(server_params(daemon_home, cwd=sirh.root)) as client:
        runtime = ScriptedRuntime(client)
        run = await runtime.analyse("L3")
        assert run.result["items"] == 0 and run.result["counts"]["blocked"] > 100
        assert egress_rows(daemon_home, sirh.kb) == []  # analyze sends no text and logs nothing
        doc = next(d for d in sirh.truth["documents"] if has_text(d) and d["fragments"] > 3)
        reply = await runtime.tool("doc_text", {"doc": doc["path"]})
        assert reply.is_error and reply.structured_content["code"] == "egress_blocked"
        assert reply.structured_content["data"]["reason"] == "local_only"
        rows = egress_rows(daemon_home, sirh.kb)
        assert len(rows) == doc["fragments"] and {r[0] for r in rows} == {"blocked"}


@pytest.mark.slow
async def test_a_daemon_killed_during_an_analysis_resumes_it_once(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base, kb = await _base(daemon_home, tmp_path, BIG)
    async with DaemonClient(daemon_home) as client:
        await client.job_wait((await client.call("kb.scan", {"kb": kb}))["job_id"], 120)
        old = (await client.connect())["pid"]
        job_id = (await client.call("kb.analyze", {"kb": kb}))["job_id"]
        async with asyncio.timeout(60):
            while (await client.call("job.status", {"job_id": job_id}))["state"] != "running":
                await asyncio.sleep(0.02)
        hard_kill(old)
        async with asyncio.timeout(30):
            while True:  # the client starts a new daemon; opening the base resumes the job
                try:
                    await client.open_kb(base)
                    break
                except TctError as exc:
                    assert exc.code == ErrorCode.daemon_unavailable
                    await asyncio.sleep(0.1)
        assert client.info["pid"] != old
        done = await client.job_wait(job_id, 180)
        assert done["state"] == "succeeded", done
        assert done["result"]["items"] == BIG and done["result"]["worklist_id"] == f"wl-{job_id}"
        started = await client.call(
            "kb.log", {"kb": kb, "kinds": ["analysis.started"], "limit": 50}
        )
        assert len(started["events"]) == 1  # resumed, not started twice


@pytest.mark.skipif(
    not os.environ.get("TCT_TEST_MODELS"),
    reason="set TCT_TEST_MODELS to a TCT_HOME with the weights",
)
async def test_the_installed_tier_0_model_writes_the_person_sidecar(tmp_path: Path) -> None:
    models = TctHome(Path(os.environ["TCT_TEST_MODELS"])).models_dir
    home = TctHome(tmp_path / "home")
    home.models_dir.parent.mkdir(parents=True)
    try:
        home.models_dir.symlink_to(models, target_is_directory=True)
    except OSError:  # Windows without the symlink privilege: a junction needs none
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(home.models_dir), str(models)],
            check=True,
            capture_output=True,
        )
    root = tmp_path / "base"
    root.mkdir()
    (root / "letter.txt").write_text(
        "Marie Durand wrote to Jean Martin about the contract of 12 May. " * 6, encoding="utf-8"
    )
    async with open_client(home.root) as client:
        kb = await start(client, root)
        await scan_result(client, kb)
        started = await client.call("kb.analyze", {"kb": kb})
        status = await client.job_wait(started["job_id"], 600)
        assert status["state"] == "succeeded", status["error"]
        result = status["result"]
        assert not any("used the runtime" in w for w in result["warnings"]), result["warnings"]
        assert result["local_cpu_minutes"] > 0
        sidecars = list(base_of(client, kb).local_dir.rglob("*.pii.json"))
        assert sidecars and '"person"' in sidecars[0].read_text(encoding="utf-8")
