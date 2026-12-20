"""The dialogue of the embedded runtime (AL3c): a chat turn is a job that streams its text, its tool
calls, its views and its questions as events; only the user answers a question."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from mcp.types import ElicitRequestURLParams

from telcontar.agent.chat import asker
from telcontar.core.client import InProcessClient
from telcontar.core.commands.chat import CHAT_ACTOR, QUESTIONS, Journey
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.safety.keystore import KeyStore
from telcontar.mcp.prompts import ENABLED
from tests.agent.conftest import KEY, config_for
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, Step, Turn, script
from tests.support.keyring import InMemoryKeyring
from tests.support.plans import make_plan, preview, stored


@pytest.fixture
def provider(client: InProcessClient, keyring_backend: InMemoryKeyring) -> Any:
    def use(fake: FakeLLM) -> None:
        client.engine.config = config_for(fake.url)
        KeyStore(keyring_backend).set("fake", KEY)

    return use


def listen(client: InProcessClient) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    client.engine.add_listener(
        lambda event: seen.append(event) if event["type"].startswith("runtime.chat") else None
    )
    return seen


async def send(client: InProcessClient, kb: str, text: str, **more: Any) -> dict[str, Any]:
    started = await client.call("runtime.chat", {"kb": kb, "text": text, **more})
    done = await client.job_wait(started["job_id"])
    assert done["state"] == "succeeded", done["error"]
    return dict(done["result"])


async def test_a_turn_streams_its_text_tools_and_views_and_the_chat_goes_on(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    steps: list[Step] = [
        ("load_capability", {"id": "tct-dialogue"}),
        ("kb_status", {}),
        ("kb_dashboard", {}),
    ]
    seen = listen(client)
    linked: list[dict[str, Any]] = []

    async def view_link(asked: dict[str, Any]) -> dict[str, Any]:  # the daemon's, in a daemon
        linked.append(asked)
        return {"url": "http://127.0.0.1:1/ui/dashboard/current?t=x"}

    client.engine.view_link = view_link
    with FakeLLM(script(*steps), key=KEY) as fake:
        provider(fake)
        said = await send(client, kb, "What does this base hold?")
        assert [a["view"] for a in linked] == ["dashboard"]
        assert "/ui/dashboard/current" in fake.requests[3]["body"]  # the link, in the result
        assert said["text"].strip() == FINAL_TEXT and said["stopped"] == "done"
        assert said["tools"] == ["load_capability", "kb_status", "kb_dashboard"]
        assert said["requests"] == 4 and said["total_tokens"] > 0
        first = fake.requests[0]
        assert first["stream"] and "load_capability" in first["tools"]
        assert not any(name.startswith("view_") for name in first["tools"])  # app-only tools
        body = "answer from the base, with sources"
        assert body not in first["body"]  # a skill's body comes only once it is loaded
        assert body in fake.requests[1]["body"]

        again = await send(client, kb, "And the duplicates?", chat_id=said["chat_id"])
        assert again["chat_id"] == said["chat_id"]
        assert "What does this base hold?" in fake.requests[-1]["body"]  # the turn before

    await asyncio.sleep(0.05)
    deltas = "".join(e["delta"] for e in seen if e["type"] == "runtime.chat.text")
    assert deltas.split() == FINAL_TEXT.split() * 2  # the fake streams it word by word
    tools = [e["tool"] for e in seen if e["type"] == "runtime.chat.tool"]
    assert tools[:3] == ["load_capability", "kb_status", "kb_dashboard"]
    [view] = [e for e in seen if e["type"] == "runtime.chat.view"]
    assert (view["view"], view["id"], view["chat_id"]) == ("dashboard", "current", said["chat_id"])


async def test_a_journey_starts_from_its_prompt(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    assert set(Journey.__args__) == ENABLED  # type: ignore[attr-defined]
    with FakeLLM(script(), key=KEY) as fake:
        provider(fake)
        await send(client, kb, "only the reports folder", prompt="check")
        opening = fake.requests[0]["turn"].prompt
        assert "kb_status" in opening and "only the reports folder" in opening


async def test_a_form_goes_to_the_user_and_only_the_user_answers_it(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    plan_id = await make_plan(
        client, kb, [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "A"}]
    )
    token = (await preview(client, kb, plan_id))["confirm_token"]
    apply: Step = ("plan_apply", {"plan_id": plan_id, "confirm_token": token})
    refused: list[str] = []

    def answer(event: dict[str, Any]) -> None:
        if event["type"] != "runtime.chat.ask":
            return
        assert event["schema"]["properties"]["approve"]["type"] == "boolean"
        wire = {"request_id": event["request_id"], "action": "accept", "content": {"approve": True}}

        async def reply() -> None:
            try:  # the model's own actor may not answer for the user
                await client.engine.call("runtime.answer", wire, actor=CHAT_ACTOR)
            except TctError as exc:
                refused.append(exc.code)
            await client.call("runtime.answer", wire)

        asyncio.ensure_future(reply())

    client.engine.add_listener(answer)
    with FakeLLM(script(apply), key=KEY) as fake:
        provider(fake)
        said = await send(client, kb, "Apply the plan.")
        result = fake.requests[1]["turn"].result("plan_apply")
    assert refused == [ErrorCode.approval_required]
    assert said["tools"] == ["plan_apply"] and "job_id" in json.dumps(result)
    assert stored(client, kb, plan_id).approval["via"] == "elicitation"
    with pytest.raises(TctError) as caught:  # answered once, and the turn is over
        await client.call("runtime.answer", {"request_id": "nope", "action": "decline"})
    assert caught.value.code == ErrorCode.invalid_argument


async def test_a_model_starts_no_turn_and_a_url_form_is_declined(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    with FakeLLM(key=KEY) as fake:
        provider(fake)
        with pytest.raises(TctError) as caught:
            await client.engine.call("runtime.chat", {"kb": kb, "text": "hi"}, actor=CHAT_ACTOR)
        assert caught.value.code == ErrorCode.approval_required
    asked: list[dict[str, Any]] = []
    client.engine.add_listener(asked.append)
    handler = asker(client.engine, kb, {"chat_id": "C", "job_id": "J"}, QUESTIONS, lambda: None)
    url = ElicitRequestURLParams(
        mode="url", message="Sign in", url="https://example.com", elicitation_id="E"
    )
    answer = await handler("Sign in", None, url, None)
    assert answer.action == "decline" and asked == []


async def test_a_turn_stops_at_its_request_limit(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    def forever(_turn: Turn) -> Step | str:
        return "kb_status", {}

    with FakeLLM(forever, key=KEY) as fake:
        provider(fake)
        said = await send(client, kb, "Loop.")
    assert said["stopped"] == "limit" and said["requests"] == 30


def test_every_skill_loads_as_a_capability() -> None:
    from telcontar.agent.chat import skills
    from telcontar.agent.driver import SKILLS

    loaded = skills()
    assert [c.id for c in loaded] == sorted(p.name for p in SKILLS.iterdir() if p.is_dir())
    assert all(c.defer_loading and c.description for c in loaded)


async def test_a_page_polls_the_events_of_a_chat_with_a_cursor(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    with FakeLLM(script(("kb_status", {})), key=KEY) as fake:
        provider(fake)
        said = await send(client, kb, "How is the base?")
    chat = said["chat_id"]
    page = await client.call("runtime.chat_events", {"chat_id": chat})
    kinds = [event["type"] for event in page["events"]]
    assert kinds[0] == "runtime.chat.tool" and kinds.count("runtime.chat.tool") == 1
    assert [event["seq"] for event in page["events"]] == list(range(page["next"]))
    text = "".join(e["delta"] for e in page["events"] if e["type"] == "runtime.chat.text")
    assert text == said["text"]  # every delta is there once the job has ended
    later = await client.call("runtime.chat_events", {"chat_id": chat, "since": page["next"]})
    assert later == {"events": [], "next": page["next"]}
    assert (await client.call("runtime.chat_events", {"chat_id": "none"}))["events"] == []
    with pytest.raises(TctError) as caught:
        await client.engine.call("runtime.chat_events", {"chat_id": chat}, actor=CHAT_ACTOR)
    assert caught.value.code == ErrorCode.approval_required
