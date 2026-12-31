"""The dialogue of the embedded runtime (AL3c): one chat turn over the whole telcontar facade, with
the skills as capabilities the model loads when it needs one.

The turn runs on a job's thread and loop; the engine runs on the daemon's. What the user must see
goes out as engine events. A form of the server (a plan to approve, a state to confirm) goes to the
user as a ``runtime.chat.ask`` event and waits for ``runtime.answer``, a command the user
alone may call: the model never answers it. A form that sends the user to a URL is declined.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic_ai import Agent, capture_run_messages
from pydantic_ai.capabilities import Capability
from pydantic_ai.exceptions import ModelRateLimitError, UsageLimitExceeded
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    ModelMessage,
    ModelMessagesTypeAdapter,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
)
from pydantic_ai.run import AgentRunResultEvent
from pydantic_ai.usage import RunUsage, UsageLimits

from telcontar.agent.driver import SKILLS
from telcontar.agent.model import ReasoningEffortCompat, rate_limited
from telcontar.agent.runtime import build_toolset
from telcontar.core import chats
from telcontar.core.commands.chat import CHAT_ACTOR, EVENTS, Questions
from telcontar.core.engine import Engine
from telcontar.core.jobs import JobCancelled, JobInterrupted

MAX_REQUESTS = 30
"""Model requests in one turn: a journey takes a few tens of tool calls at most."""
MAX_TURNS = 10
"""Turns of one chat the model sees again: older ones fall away, whole."""
ANSWER_WAIT_S = 900.0
POLL_S = 0.2


INSTRUCTIONS = """\
You are the assistant of the telcontar app, on its Conversations screen. The user has already chosen the \
base, a folder of documents, and it is open: leave out the `kb` argument of the tools, and never ask \
for the path or the name of the base.
Before you answer a question about telcontar itself (where something is, how to do it), load the \
skill tct-help, and name only the screens and commands it lists. The menu and the settings are \
written in "{app}", the screens of this base in "{base}".
Say that you did something only when a tool did it. Offer to go on only when a next step would change \
something; else say what blocks and what the user can do.
Answer in the language of the user, briefly."""


def history(folder: Path, chat_id: str) -> list[ModelMessage]:
    """What the model sees again: the last whole turns (a tool call never loses its result)."""
    turns = [t["messages"] for t in chats.turns(folder, chat_id) if t["messages"]]
    return [
        message
        for turn in turns[-MAX_TURNS:]
        for message in ModelMessagesTypeAdapter.validate_python(turn)
    ]


def skills() -> list[Capability[None]]:
    """Every skill of the plugin, loaded on demand: its description is shown, its body is not."""
    found: list[Capability[None]] = []
    for path in sorted(SKILLS.glob("*/SKILL.md")):
        _, head, body = path.read_text(encoding="utf-8").split("---", 2)
        meta = yaml.safe_load(head)
        found.append(
            Capability(
                id=meta["name"],
                description=meta["description"],
                instructions=body.strip(),
                defer_loading=True,
            )
        )
    return found


def unanswered(run: list[ModelMessage]) -> list[Any]:
    """The messages of a turn that ended on a refused request, as a chat keeps them: every tool call
    has its result, and only the model's next answer misses."""
    mine = [message for message in run if message.run_id == run[-1].run_id] if run else []
    return ModelMessagesTypeAdapter.dump_python(mine, mode="json")


def tell(engine: Engine, type: str, kb: str, ids: dict[str, str], **data: Any) -> None:
    """One event of a turn: to the daemon's subscribers, and to the buffer the app polls."""
    EVENTS.add(ids["chat_id"], {"type": type, "job_id": ids["job_id"], **data})
    engine.notify(type, kb, **ids, **data)


def asker(
    engine: Engine,
    kb: str,
    ids: dict[str, str],
    questions: Questions,
    between: Callable[[], None],
) -> Any:
    """The elicitation handler of a turn: the user answers, through ``runtime.answer``."""

    async def handler(message: str, _response_type: Any, params: Any, _context: Any) -> Any:
        from fastmcp.client.elicitation import ElicitResult
        from mcp.types import ElicitRequestFormParams

        if not isinstance(params, ElicitRequestFormParams):
            return ElicitResult(action="decline")  # never send the user to a page a server picks
        request_id = questions.ask()
        try:
            tell(
                engine,
                "runtime.chat.ask",
                kb,
                ids,
                request_id=request_id,
                message=message,
                schema=params.requested_schema,
            )
            waited = 0.0
            while (answer := questions.answered(request_id)) is None:
                try:
                    between()
                except JobCancelled, JobInterrupted:
                    return ElicitResult(action="cancel")  # the turn's own loop then stops it
                if waited >= ANSWER_WAIT_S:
                    return ElicitResult(action="cancel")
                await asyncio.sleep(POLL_S)
                waited += POLL_S
        finally:
            questions.drop(request_id)
        action, content = answer
        return ElicitResult(action=action, content=content if action == "accept" else None)

    return handler


@dataclass
class Said:
    text: str = ""
    tools: list[str] = field(default_factory=list)
    views: list[dict[str, Any]] = field(default_factory=list)
    stopped: str = "done"
    usage: RunUsage = field(default_factory=RunUsage)


async def _opening(toolset: Any, prompt: str | None, text: str) -> str:
    """The user's message, or the journey's prompt with it (the server composes the prompt)."""
    if prompt is None:
        return text
    arguments = {"question": text} if prompt == "ask" else {"instructions": text}
    found = await toolset.get_prompt(prompt, arguments)
    return "\n\n".join(str(m.content) for m in found.messages)


async def turn(
    engine: Engine,
    kb: str,
    chat_id: str,
    text: str,
    model: Any,
    *,
    prompt: str | None = None,
    lang: str = "en",
    limit_tokens: int | None = None,
    job_id: str = "",
    shown: str = "",
    questions: Questions,
    between: Callable[[], None] = lambda: None,
    on_wait: Callable[[float], None] = lambda _seconds: None,
) -> Said:
    """One turn of ``chat_id`` on ``kb``: the user's ``text`` (or a journey's prompt with it), the
    model's answer, streamed as events. ``shown`` is kept as the user's words when the journey
    starts with no text. ``between`` raises when the turn is cancelled. ``on_wait`` is told how long
    a rate limit makes the turn wait, then 0."""
    ids = {"chat_id": chat_id, "job_id": job_id}
    said = Said()
    folder = engine.home.kb_dir(kb)
    messages: list[Any] = []
    if isinstance(model, ReasoningEffortCompat):
        model.between, model.on_wait = between, on_wait

    def seen_view(asked: dict[str, Any]) -> None:
        shown: dict[str, Any] = {key: asked[key] for key in ("view", "id", "draft") if key in asked}
        if "draft" in shown:  # each correction is a new draft: the last one counts
            said.views = [view for view in said.views if "draft" not in view]
        said.views.append(shown)
        tell(engine, "runtime.chat.view", kb, ids, **shown)

    toolset = build_toolset(
        engine,
        CHAT_ACTOR,
        kb,
        lang,
        elicitation_handler=asker(engine, kb, ids, questions, between),
        seen_view=seen_view,
    )
    agent: Agent[None, str] = Agent(
        model,
        instructions=INSTRUCTIONS.format(app=engine.config.language or lang, base=lang),
        toolsets=[toolset],
        capabilities=skills(),
    )
    limits = UsageLimits(request_limit=MAX_REQUESTS, total_tokens_limit=limit_tokens)

    fresh = False  # a new message starts: a paragraph of its own (#87)

    def say(piece: str, start: bool = False) -> None:
        nonlocal fresh
        fresh = fresh or start
        if piece:
            if fresh and said.text:
                piece = "\n\n" + piece
            fresh = False
            said.text += piece
            tell(engine, "runtime.chat.text", kb, ids, delta=piece)

    with capture_run_messages() as run:
        async with toolset:
            opening = await _opening(toolset, prompt, text)
            try:
                async with agent.run_stream_events(
                    opening,
                    message_history=history(folder, chat_id),
                    usage_limits=limits,
                    usage=said.usage,
                ) as events:
                    async for event in events:
                        between()
                        if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
                            say(event.part.content, start=True)
                        elif isinstance(event, PartDeltaEvent) and isinstance(
                            event.delta, TextPartDelta
                        ):
                            say(event.delta.content_delta)
                        elif isinstance(event, FunctionToolCallEvent):
                            said.tools.append(event.part.tool_name)
                            tell(engine, "runtime.chat.tool", kb, ids, tool=event.part.tool_name)
                        elif isinstance(event, AgentRunResultEvent):
                            messages = ModelMessagesTypeAdapter.dump_python(
                                list(event.result.new_messages()), mode="json"
                            )
            except ModelRateLimitError as exc:
                said.stopped = "failed"
                messages = unanswered(run)  # nothing was wrong with it: the user can say "go on"
                raise rate_limited() from exc
            except UsageLimitExceeded:
                said.stopped = "limit"  # the model does not see it again: a tool call has no answer
            except BaseException:
                said.stopped = "failed"
                raise
            finally:  # what the user said and saw stays, however the turn ended
                chats.add_turn(
                    folder,
                    chat_id,
                    {
                        "job_id": job_id,
                        "user": shown or text,
                        "text": said.text,
                        "tools": said.tools,
                        "views": said.views,
                        "stopped": said.stopped,
                        "total_tokens": said.usage.total_tokens,
                        "messages": messages,
                    },
                )
    return said
