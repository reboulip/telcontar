"""The dialogue of the embedded runtime (AL3c): a chat turn is a job that streams its text, its tool
calls, its views and its questions as events; only the user answers a question."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from mcp.types import ElicitRequestURLParams

from telcontar.agent import model as model_module
from telcontar.agent.chat import asker, history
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
        assert "never ask for the path" in first["body"] and "tct-help" in first["body"]  # (#91)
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


async def test_each_message_of_a_turn_is_a_paragraph(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    steps: list[Step] = [
        ("kb_status", {}, "First sample read."),
        ("kb_status", {}),  # no text with this call
        ("kb_status", {}, "Second sample read."),
    ]
    seen = listen(client)
    with FakeLLM(script(*steps, final="Done."), key=KEY) as fake:
        provider(fake)
        said = await send(client, kb, "Discover the base")
    await asyncio.sleep(0.05)
    wanted = ["First sample read.", "Second sample read.", "Done."]
    assert said["text"].strip().split("\n\n") == wanted
    streamed = "".join(e["delta"] for e in seen if e["type"] == "runtime.chat.text")
    kept = await client.call("runtime.chat_get", {"kb": kb, "chat_id": said["chat_id"]})
    assert streamed == said["text"] == kept["turns"][0]["text"]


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
    again: list[dict[str, Any]] = []
    listed: list[dict[str, Any]] = []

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
            listed.extend((await client.call("runtime.chats", {"kb": kb}))["chats"])
            await client.call("runtime.answer", wire)
            page = await client.call("runtime.chat_events", {"chat_id": event["chat_id"]})
            again.extend(e for e in page["events"] if e["type"] == "runtime.chat.ask")

        asyncio.ensure_future(reply())

    client.engine.add_listener(answer)
    with FakeLLM(script(apply), key=KEY) as fake:
        provider(fake)
        said = await send(client, kb, "Apply the plan.")
        result = fake.requests[1]["turn"].result("plan_apply")
    assert refused == [ErrorCode.approval_required]
    assert again == []  # a page that comes back to the turn is not asked twice
    [row] = listed  # a conversation whose first turn still runs is in the list
    assert (row["chat_id"], row["title"]) == (said["chat_id"], "Apply the plan.") and row["running"]
    [row] = (await client.call("runtime.chats", {"kb": kb}))["chats"]
    assert not row["running"]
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


async def test_a_conversation_outlives_the_daemon(
    client: InProcessClient, kb: str, provider: Any, tct_home: Path
) -> None:
    with FakeLLM(script(("kb_dashboard", {})), key=KEY) as fake:
        provider(fake)
        said = await send(client, kb, "What does this base hold?")
    chat = said["chat_id"]
    # Nothing is in memory only: the files alone give the page and the model the conversation.
    assert [p.stem for p in (tct_home / "kbs" / kb / "chats").iterdir()] == [chat]
    with FakeLLM(script(), key=KEY) as fake:
        provider(fake)
        await send(client, kb, "And then?", chat_id=chat)
        assert "What does this base hold?" in fake.requests[0]["body"]
    [row] = (await client.call("runtime.chats", {"kb": kb}))["chats"]
    assert (row["chat_id"], row["title"]) == (chat, "What does this base hold?")
    shown = await client.call("runtime.chat_get", {"kb": kb, "chat_id": chat})
    assert [t["user"] for t in shown["turns"]] == ["What does this base hold?", "And then?"]
    assert shown["turns"][0]["views"] == [{"view": "dashboard", "id": "current"}]
    assert shown["running"] is None and "messages" not in shown["turns"][0]


async def test_a_failed_turn_is_shown_again_but_the_model_does_not_see_it(
    client: InProcessClient, kb: str, provider: Any, tct_home: Path
) -> None:
    def broken(_turn: Turn) -> Step | str:
        raise RuntimeError("the provider broke")

    with FakeLLM(broken, key=KEY) as fake:
        provider(fake)
        started = await client.call("runtime.chat", {"kb": kb, "text": "Hello"})
        done = await client.job_wait(started["job_id"], 60)
    assert done["state"] == "failed"
    shown = await client.call("runtime.chat_get", {"kb": kb, "chat_id": started["chat_id"]})
    assert [(t["user"], t["stopped"]) for t in shown["turns"]] == [("Hello", "failed")]
    assert history(tct_home / "kbs" / kb, started["chat_id"]) == []


async def test_a_rate_limit_that_lasts_is_named_and_the_chat_keeps_what_was_done(
    client: InProcessClient, kb: str, provider: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(model_module, "MAX_WAIT_S", 0)

    def policy(turn: Turn) -> Step | str:
        if turn.results:
            return FINAL_TEXT
        fake.limited = [None]  # the request after this tool call
        return "kb_status", {}

    with FakeLLM(policy, key=KEY) as fake:
        provider(fake)
        started = await client.call("runtime.chat", {"kb": kb, "text": "Count the documents"})
        failed = await client.job_wait(started["job_id"])
        assert failed["state"] == "failed"
        assert failed["error"]["code"] == ErrorCode.model_unavailable
        assert failed["error"]["data"]["reason"] == "rate_limited"
        await send(client, kb, "Go on", chat_id=started["chat_id"])
        again = fake.requests[-1]["body"]
    assert "Count the documents" in again and "Go on" in again  # nothing to say or do again
    assert [name for name, _ in fake.requests[-1]["turn"].results] == ["kb_status"]


async def test_a_turn_that_waits_says_it_and_can_be_stopped(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    with FakeLLM(key=KEY) as fake:
        fake.limited = ["60"]
        provider(fake)
        started = await client.call("runtime.chat", {"kb": kb, "text": "Hello"})
        job = await client.call("job.status", {"job_id": started["job_id"]})
        while not job["waiting"]:
            assert job["state"] in ("queued", "running")
            await asyncio.sleep(0.05)
            job = await client.call("job.status", {"job_id": started["job_id"]})
        assert job["waiting"] == 60
        await client.call("job.cancel", {"job_id": started["job_id"]})
        assert (await client.job_wait(started["job_id"], 10))["state"] == "cancelled"


async def test_the_conversations_are_the_users_and_an_id_names_no_other_file(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    for method, more in (("runtime.chats", {}), ("runtime.chat_get", {"chat_id": "x"})):
        with pytest.raises(TctError) as caught:
            await client.engine.call(method, {"kb": kb, **more}, actor=CHAT_ACTOR)
        assert caught.value.code == ErrorCode.approval_required
    with FakeLLM(key=KEY) as fake:
        provider(fake)
        for method, more in (("runtime.chat_get", {}), ("runtime.chat", {"text": "hi"})):
            with pytest.raises(TctError) as caught:
                await client.call(method, {"kb": kb, "chat_id": "../../config", **more})
            assert caught.value.code == ErrorCode.invalid_argument
        assert fake.requests == []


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


async def test_a_journey_starts_with_no_text_and_the_chat_is_named_after_it(
    client: InProcessClient, kb: str, provider: Any
) -> None:
    client.engine.config = client.engine.config.model_copy(update={"language": "fr"})
    with FakeLLM(script(), key=KEY) as fake:
        provider(fake)
        client.engine.config = client.engine.config.model_copy(update={"language": "fr"})
        started = await client.call("runtime.chat", {"kb": kb, "prompt": "discover"})
        assert (await client.job_wait(started["job_id"]))["state"] == "succeeded"
        assert started["said"] == "Découvrir la base"
        assert "tct-discover" in fake.requests[0]["turn"].prompt
        assert "Découvrir la base" not in fake.requests[0]["turn"].prompt  # only what it says
    rows = (await client.call("runtime.chats", {"kb": kb}))["chats"]
    assert [row["title"] for row in rows] == ["Découvrir la base"]
    for blank in ({}, {"text": " \n"}, {"prompt": "ask"}, {"text": " ", "prompt": "ask"}):
        with pytest.raises(TctError) as refused:
            await client.call("runtime.chat", {"kb": kb, **blank})
        assert refused.value.code == ErrorCode.invalid_argument
