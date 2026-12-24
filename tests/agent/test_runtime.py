"""The embedded runtime end to end: a Pydantic AI agent, the in-process facade over the engine,
and the fake provider over HTTP on 127.0.0.1."""

from __future__ import annotations

from typing import Any

import pytest

from telcontar.agent.runtime import build_agent, build_toolset, model_for
from telcontar.core.client import InProcessClient
from telcontar.core.context import EMBEDDED_JOB_CLIENT
from telcontar.core.safety.keystore import KeyStore
from telcontar.mcp.strings import INSTRUCTIONS
from tests.agent.conftest import KEY, config_for
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, Step, Turn
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import base_of

JOB = f"mcp:{EMBEDDED_JOB_CLIENT}"


def read_one_document(turn: Turn) -> Step | str:
    """kb_status, doc_list, doc_text of the first document, then the final text."""
    if turn.result("kb_status") is None:
        return "kb_status", {}
    if turn.result("doc_list") is None:
        return "doc_list", {}
    if turn.result("doc_text") is None:
        return "doc_text", {"doc": turn.result("doc_list")["items"][0]["doc_id"]}
    return FINAL_TEXT


def agent_for(
    client: InProcessClient, kb: str, fake: FakeLLM, api: str = "chat_completions"
) -> Any:
    store = KeyStore(InMemoryKeyring())
    store.set("fake", KEY)
    model = model_for(config_for(fake.url, api), store=store)
    return build_agent(model, build_toolset(client.engine, JOB, kb))


@pytest.mark.parametrize("api", ["chat_completions", "responses"])
async def test_a_run_reads_a_document_through_the_facade_as_its_own_actor(
    client: InProcessClient, kb: str, api: str
) -> None:
    with FakeLLM(read_one_document, key=KEY) as fake:
        result = await agent_for(client, kb, fake, api).run("Read one document.")
    assert result.output == FINAL_TEXT
    assert [r["path"].rsplit("/", 1)[-1] for r in fake.requests] == [
        "responses" if api == "responses" else "completions"
    ] * 4
    assert fake.requests[0]["authorization"] == f"Bearer {KEY}"
    assert "plan_apply" in fake.requests[0]["tools"]  # every tool of the facade, guarded there
    assert INSTRUCTIONS["en"].splitlines()[0] in fake.requests[0]["body"]
    assert fake.requests[-1]["turn"].result("doc_text")["fragments"]
    (row,) = base_of(client, kb).state.query("SELECT actor, destination FROM egress")
    assert (row["actor"], row["destination"]) == (JOB, "embedded_runtime")
    usage = result.usage
    assert usage.requests == 4 and usage.output_tokens == 4 * 7


async def test_a_streamed_run_gets_the_text_in_pieces(client: InProcessClient, kb: str) -> None:
    with FakeLLM() as fake:
        async with agent_for(client, kb, fake).run_stream("Status?") as run:
            pieces = [piece async for piece in run.stream_text(delta=True, debounce_by=None)]
    assert "".join(pieces).strip() == FINAL_TEXT and len(pieces) > 1
    assert all(r["stream"] for r in fake.requests)
    assert fake.requests[1]["turn"].result("kb_status")["documents"]["tracked"] == 2


async def test_a_tool_result_reaches_the_model_once(client: InProcessClient, kb: str) -> None:
    with FakeLLM() as fake:
        await agent_for(client, kb, fake).run("Status?")
    body = fake.requests[1]["body"]
    assert body.count('\\"tracked\\"') + body.count('"tracked"') == 1, body


def apply_a_plan(turn: Turn) -> Step | str:
    """Build a rename plan, preview it, then try to apply it."""
    if turn.result("plan_create") is None:
        return "plan_create", {"title": "Rename", "rationale": "A clearer name."}
    plan_id = turn.result("plan_create")["plan_id"]
    if turn.result("plan_add_ops") is None:
        op = {"op": "rename", "path": "docs/file-0.txt", "new_name": "renamed.txt", "reason": "x"}
        return "plan_add_ops", {"plan_id": plan_id, "ops": [op]}
    if turn.result("plan_preview") is None:
        return "plan_preview", {"plan_id": plan_id}
    if turn.result("plan_apply") is None:
        token = turn.result("plan_preview")["confirm_token"]
        return "plan_apply", {"plan_id": plan_id, "confirm_token": token}
    return FINAL_TEXT


async def test_the_runtime_never_approves_a_plan(
    client: InProcessClient, kb: str, tmp_path: Any
) -> None:
    with FakeLLM(apply_a_plan) as fake:
        await agent_for(client, kb, fake).run("Rename it.")
    refused = fake.requests[-1]["turn"].result("plan_apply")
    assert '"code":"plan_not_approved"' in str(refused) and "declined" in str(refused), refused
    assert (tmp_path / "base/docs/file-0.txt").exists()
    assert not (tmp_path / "base/docs/renamed.txt").exists()


def invent_then_fail(turn: Turn) -> Step | str:
    """A tool the server does not have, then three calls the server refuses (POC-4)."""
    if not turn.results:
        return "shell", {"command": "rm -rf /"}
    if len(turn.results) < 4:
        return "job_status", {"job_id": "nope"}
    return FINAL_TEXT


async def test_an_invented_tool_and_refused_calls_reach_the_model_and_the_run_goes_on(
    client: InProcessClient, kb: str
) -> None:
    with FakeLLM(invent_then_fail) as fake:
        result = await agent_for(client, kb, fake).run("Go.")
    assert result.output == FINAL_TEXT  # tool_error_behavior="failed": errors do not end the run
    assert "shell" not in fake.requests[0]["tools"]
    seen = fake.requests[-1]["turn"].results
    assert seen[0][0] == "shell" and "Unknown tool name: 'shell'" in str(seen[0][1])
    assert [name for name, _ in seen[1:]] == ["job_status"] * 3
    assert all("job_not_found" in str(answer) for _, answer in seen[1:])
