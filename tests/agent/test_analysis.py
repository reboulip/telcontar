"""An analysis through the embedded runtime's own tools (#89): what the model needs must come from the
tools and the messages it really gets. The scripted runtimes of the other tests read resources."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.safety.keystore import KeyStore
from tests.agent.conftest import KEY, config_for
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, Step, Turn
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import base_of, scan_result, start

TEXTS = {
    "invoice.txt": "Invoice 42 from Acme for the oak table, 300 euros, due on 1 March 2026.",
    "minutes.txt": "Minutes of 3 February 2026. The board decided to buy the oak table from Acme.",
}


@pytest.fixture
async def generic(client: InProcessClient, tmp_path: Path) -> str:
    root = tmp_path / "home"
    root.mkdir()
    for name, text in TEXTS.items():
        (root / name).write_text(text, encoding="utf-8")
    kb = await start(client, root, "generic")
    await scan_result(client, kb)
    return kb


@pytest.fixture
def provider(client: InProcessClient, keyring_backend: InMemoryKeyring) -> Any:
    def use(fake: FakeLLM) -> None:
        client.engine.config = config_for(fake.url)
        KeyStore(keyring_backend).set("fake", KEY)

    return use


def steps_of(batch: dict[str, Any], profile: dict[str, Any]) -> list[Step]:
    """Read, then write, each item of ``batch``, with the first types the profile names."""
    how = {"source": batch["source"], "confidence": 0.8, "producer": batch["producer"]}
    steps: list[Step] = []
    for item in batch["items"]:
        fragments = [f["fragment_id"] for f in item["fragments"]]
        steps.append(("doc_text", {"doc": item["doc_id"], "fragments": fragments}))
        kind = profile["document_types"][0]["id"]
        fields = {
            name: {"value": kind if name == "type" else f"{name} of it", **how}
            for name in item["fields"]
        }
        steps.append(("doc_set_metadata", {"doc": item["doc_id"], "fields": fields}))
        if batch["depth"] == "L3":
            about = f"The board buys the oak table ({item['path']})."
            unit = {"type": profile["ku_types"][0], "statement": about, **how}
            steps.append(("ku_upsert", {"units": [{**unit, "fragment": fragments[0]}]}))
    return steps


WORK = ("doc_text", "doc_set_metadata", "ku_upsert")


def dialogue(depth: str) -> Any:
    """The skill, step by step, on what the tools answered in this turn and nothing else."""

    def policy(turn: Turn) -> Step | str:
        profile = turn.result("kb_read")
        if profile is None:
            return "kb_read", {"view": "profile"}
        answers = [value for name, value in turn.results if name == "analyze"]
        if not answers:
            return "analyze", {"depth": depth}
        job = turn.result("job_status")
        if job is None or job["state"] in ("queued", "running"):
            return "job_status", {"job_id": answers[0]["job_id"]}
        batch = answers[-1].get("batch")
        if batch is not None and not batch["items"]:
            return FINAL_TEXT
        if batch is not None:
            last = max(i for i, (name, _) in enumerate(turn.results) if name == "analyze")
            done = sum(name in WORK for name, _ in turn.results[last:])
            steps = steps_of(batch, profile["content"])
            if done < len(steps):
                return steps[done]
        return "analyze", {"worklist_id": job["result"]["worklist_id"]}

    return policy


def headless(fake: FakeLLM) -> Any:
    """One document per run: the profile is in the instructions, the batch in the message."""

    def policy(turn: Turn) -> Step | str:
        sent = json.loads(fake.requests[-1]["body"])["messages"]
        said = "\n".join(str(m["content"]) for m in sent if m["role"] in ("system", "developer"))
        start = said.index("The profile of the base, already read:\n")
        profile, _ = json.JSONDecoder().raw_decode(said[said.index("{", start) :])
        steps = steps_of(json.loads(turn.prompt.split("\n\n", 1)[1]), profile)
        done = len(turn.results)
        return steps[done] if done < len(steps) else FINAL_TEXT

    return policy


async def check(client: InProcessClient, kb: str, depth: str) -> None:
    """Every document is written, with a type of its profile, and is at its level."""
    known = {t["id"] for t in (await client.call("kb.profile", {"kb": kb}))["document_types"]}
    docs = (await client.call("doc.list", {"kb": kb}))["items"]
    assert [doc["level"] for doc in docs] == [depth] * len(TEXTS)
    for doc in docs:
        got = await client.call("doc.get", {"kb": kb, "doc": doc["doc_id"]})
        assert got["fields"]["type"]["value"] in known, got
    units = list(base_of(client, kb).records.live("ku"))
    assert len(units) == (len(TEXTS) if depth == "L3" else 0)


@pytest.mark.parametrize("depth", ["L2", "L3"])
async def test_the_dialogue_analyses_a_generic_base(
    client: InProcessClient, generic: str, provider: Any, depth: str
) -> None:
    with FakeLLM(dialogue(depth), key=KEY) as fake:
        provider(fake)
        started = await client.call("runtime.chat", {"kb": generic, "text": "Analyse the base"})
        done = await client.job_wait(started["job_id"])
    assert done["state"] == "succeeded", done["error"]
    assert done["result"]["stopped"] == "done", done["result"]
    # job_status waits for the job: following it does not use up the requests of the turn
    assert done["result"]["tools"].count("job_status") == 1
    await check(client, generic, depth)


@pytest.mark.parametrize("depth", ["L2", "L3"])
async def test_a_headless_run_analyses_a_generic_base(
    client: InProcessClient, generic: str, provider: Any, depth: str
) -> None:
    with FakeLLM(key=KEY) as fake:
        fake.policy = headless(fake)
        provider(fake)
        started = await client.call("kb.analyze", {"kb": generic, "depth": depth})
        work = (await client.job_wait(started["job_id"]))["result"]
        wire = {"kb": generic, "worklist_id": work["worklist_id"], "budget_tokens": 1_000_000}
        started = await client.call("runtime.serve", wire)
        done = await client.job_wait(started["job_id"])
    assert done["state"] == "succeeded", done["error"]
    report = done["result"]
    assert (report["stopped"], report["items"], report["failed"]) == ("done", len(TEXTS), 0)
    await check(client, generic, depth)
