"""The dialogue of the embedded runtime (AL3c): ``runtime.chat`` runs one chat turn as a short
job, and ``runtime.answer`` answers a question the turn asks.

A turn streams what it does as events: ``runtime.chat.text`` (a piece of the answer),
``runtime.chat.tool`` (a tool it calls), ``runtime.chat.view`` (a view a tool opens) and
``runtime.chat.ask`` (a form of the server, for the user). The answer and the usage are the job's
result. Both commands are the user's: a model never starts a paid turn, and never answers a form.
"""

from __future__ import annotations

import asyncio
import threading
from collections import OrderedDict, deque
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from telcontar.core.clock import to_iso
from telcontar.core.commands import command
from telcontar.core import budget, chats
from telcontar.core.commands.runtime import user_price
from telcontar.core.context import EMBEDDED_CHAT_CLIENT, CallContext
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import new_ulid
from telcontar.core.jobs import JobContext, JobHandler, JobState
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety import egress

CHAT = "runtime_chat"
CHAT_ACTOR = f"mcp:{EMBEDDED_CHAT_CLIENT}"
Journey = Literal[
    "check", "discover", "ask", "taxonomy", "ventilate", "bundles", "capitalise", "profile"
]
"""The prompts a turn may start from: the MCP server's enabled prompts (``mcp.prompts.ENABLED``)."""
Action = Literal["accept", "decline", "cancel"]


class ChatSendParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(
        default="", max_length=20_000, description="Empty only with a journey other than ask."
    )
    chat_id: str | None = Field(
        default=None, max_length=100, description="Go on with this chat; none starts a new one."
    )
    prompt: Journey | None = Field(
        default=None, description="Start from this journey's prompt, with the text as its extra."
    )

    @model_validator(mode="after")
    def _says_something(self) -> ChatSendParams:
        if not self.text.strip() and self.prompt in (None, "ask"):
            raise ValueError("text is empty: write a question, or start from a journey")
        return self


class ChatStarted(BaseModel):
    job_id: str
    chat_id: str
    said: str
    """What the conversation shows as the user's words: the text, or the title of the journey."""


class ChatReport(BaseModel):
    chat_id: str
    text: str
    tools: list[str]
    """The tools the turn called, in order."""
    requests: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    stopped: str
    """``done``, or ``limit``: the base's token cap or the request limit ended the turn."""
    price_usd: float | None


class ChatAnswerParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(max_length=100)
    action: Action
    content: dict[str, Any] | None = Field(
        default=None, description="With accept: the form's fields, as its schema asks."
    )


class ChatAnswered(BaseModel):
    request_id: str
    action: Action


class Questions:
    """The forms the turns are waiting on, and their answers. A turn's thread waits; the user's
    ``runtime.answer`` answers once."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._asked: dict[str, tuple[Action, dict[str, Any] | None] | None] = {}

    def ask(self) -> str:
        request_id = new_ulid()
        with self._lock:
            self._asked[request_id] = None
        return request_id

    def answer(self, request_id: str, action: Action, content: dict[str, Any] | None) -> None:
        with self._lock:
            if request_id not in self._asked or self._asked[request_id] is not None:
                raise TctError(
                    ErrorCode.invalid_argument,
                    f"no question {request_id} waits for an answer",
                    "It was answered already, or its turn ended.",
                )
            self._asked[request_id] = (action, content)

    def answered(self, request_id: str) -> tuple[Action, dict[str, Any] | None] | None:
        with self._lock:
            return self._asked.get(request_id)

    def waits(self, request_id: str) -> bool:
        with self._lock:
            return request_id in self._asked and self._asked[request_id] is None

    def drop(self, request_id: str) -> None:
        with self._lock:
            self._asked.pop(request_id, None)


QUESTIONS = Questions()


class ChatEvents:
    """The ``runtime.chat.*`` events of the last chats, numbered per chat, for a page that polls
    (the app has no event stream). Filled when a turn emits, so a turn's events are all here before
    its job ends."""

    MAX_CHATS = 20
    MAX_EVENTS = 5_000
    """Per chat; the oldest go first. shortcut: a page that falls this far behind misses text,
    the job's result still carries the whole answer."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chats: OrderedDict[str, tuple[int, deque[dict[str, Any]]]] = OrderedDict()

    def add(self, chat_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            count, rows = self._chats.pop(chat_id, (0, deque(maxlen=self.MAX_EVENTS)))
            rows.append({**event, "seq": count})
            self._chats[chat_id] = (count + 1, rows)
            while len(self._chats) > self.MAX_CHATS:
                self._chats.popitem(last=False)

    def since(self, chat_id: str, seq: int) -> tuple[list[dict[str, Any]], int]:
        """The events numbered ``seq`` and after, and the number to ask from next time."""
        with self._lock:
            count, rows = self._chats.get(chat_id, (0, deque()))
            return [row for row in rows if row["seq"] >= seq], max(count, seq)


EVENTS = ChatEvents()


class EventsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chat_id: str = Field(max_length=100)
    since: int = Field(default=0, ge=0)
    """The ``next`` of the last answer; 0 the first time."""


class ChatEventsPage(BaseModel):
    events: list[dict[str, Any]]
    """``{type, seq, job_id, ...}``: text deltas, tools, views opened, questions asked."""
    next: int


def chat_handler(engine: Engine) -> JobHandler:
    def handler(job: JobContext) -> dict[str, Any]:
        from telcontar.agent import chat
        from telcontar.agent.runtime import model_for

        params = ChatSendParams.model_validate(job.params["send"])
        said = asyncio.run(
            chat.turn(
                engine,
                str(job.kb),
                job.params["chat_id"],
                params.text,
                model_for(engine.config),
                prompt=params.prompt,
                lang=job.params["lang"],
                limit_tokens=int(job.params["limit_tokens"]) or None,
                job_id=job.job_id,
                shown=job.params["said"],
                questions=QUESTIONS,
                between=job.raise_if_cancelled,
                on_wait=job.waiting,
            )
        )
        usage = said.usage
        price = user_price(engine.config)
        cost = None
        if price is not None:
            cost = round(budget.cost(price, usage.input_tokens, usage.output_tokens), 6)
        return ChatReport(
            chat_id=job.params["chat_id"],
            text=said.text,
            tools=said.tools,
            requests=usage.requests,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens,
            stopped=said.stopped,
            price_usd=cost,
        ).model_dump(mode="json")

    return handler


@command(
    "runtime.chat",
    params=ChatSendParams,
    result=ChatStarted,
    read_only=False,
    task_capable=True,
)
def chat_send(ctx: CallContext, params: ChatSendParams) -> ChatStarted:
    """One turn of the dialogue with the embedded runtime, as a job: its text, tool calls, views
    and questions come as ``runtime.chat.*`` events, its answer and usage as the job's result. One
    turn at a time per base. For the user only: the model never starts a paid turn."""
    ctx.require_user("talking to the embedded runtime")
    from telcontar.agent import providers
    from telcontar.mcp.prompts import PROMPTS

    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    if egress._withheld(CHAT_ACTOR, ctx.config, kb):
        raise TctError(
            ErrorCode.egress_blocked,
            "this base is local only: the embedded runtime may not read its documents",
            "Declare the runtime local (egress.local_runtimes) only if its model runs here.",
            {"reason": "local_only"},
        )
    providers.api_key(providers.resolve(ctx.config).id)  # fail now, not in the job
    chat_id = params.chat_id or new_ulid()
    chats.turns(ctx.home.kb_dir(kb.kb_id), chat_id)  # a bad id fails now, not in the job
    ctx.jobs.register(CHAT, chat_handler(ctx.engine))
    lang = kb.settings.lang or ctx.config.language or "en"  # the base's pin wins
    said = params.text.strip() or PROMPTS[params.prompt or "ask"].text[lang].title
    wire = {
        "send": params.model_dump(mode="json"),
        "chat_id": chat_id,
        "said": said,
        "lang": lang,
        "limit_tokens": kb.settings.cap_tokens,
    }
    job = ctx.jobs.start(CHAT, kb=kb.kb_id, params=wire)
    return ChatStarted(job_id=job.job_id, chat_id=chat_id, said=said)


@command(
    "runtime.answer",
    params=ChatAnswerParams,
    result=ChatAnswered,
    read_only=False,
    needs_kb=False,
)
def chat_answer(ctx: CallContext, params: ChatAnswerParams) -> ChatAnswered:
    """Answer a question a chat turn asked (``runtime.chat.ask``): accept with the form's fields,
    decline or cancel. For the user only: a model never answers for the user."""
    ctx.require_user("answering a question of the assistant")
    QUESTIONS.answer(params.request_id, params.action, params.content)
    return ChatAnswered(request_id=params.request_id, action=params.action)


@command(
    "runtime.chat_events",
    params=EventsParams,
    result=ChatEventsPage,
    read_only=True,
    needs_kb=False,
)
def chat_events(ctx: CallContext, params: EventsParams) -> ChatEventsPage:
    """The events of a chat since ``since``, for a page that polls while a turn runs. For the user
    only: they carry what the documents say."""
    ctx.require_user("reading the conversations")
    events, after = EVENTS.since(params.chat_id, params.since)
    # A page that comes back to a running turn reads it from the start: a question already answered
    # is not asked again.
    events = [
        e for e in events if e["type"] != "runtime.chat.ask" or QUESTIONS.waits(e["request_id"])
    ]
    return ChatEventsPage(events=events, next=after)


class ChatsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatRunning(BaseModel):
    job_id: str
    text: str
    """What the user said."""


def _running(ctx: CallContext, kb_id: str) -> dict[str, ChatRunning]:
    """The turn that runs now in each conversation of the base."""
    found = {}
    for row in ctx.jobs.jobs(kb_id):
        if row["kind"] == CHAT and row["state"] in (JobState.queued, JobState.running):
            sent = ctx.jobs.get(row["job_id"]).params
            found[sent["chat_id"]] = ChatRunning(job_id=row["job_id"], text=sent["said"])
    return found


class ChatRow(BaseModel):
    chat_id: str
    title: str
    """The first line the user wrote."""
    updated_at: str
    running: bool = False
    """A turn runs now. The file of a new conversation comes with the end of its first turn."""


class ChatList(BaseModel):
    chats: list[ChatRow]


@command("runtime.chats", params=ChatsParams, result=ChatList, read_only=True)
def chat_list(ctx: CallContext, params: ChatsParams) -> ChatList:
    """The last conversations of this base, newest first. For the user only."""
    ctx.require_user("reading the conversations")
    assert ctx.kb is not None  # needs_kb
    kb_id = ctx.kb.kb_id
    found = {row["chat_id"]: ChatRow(**row) for row in chats.listing(ctx.home.kb_dir(kb_id))}
    now = []
    for chat_id, turn in _running(ctx, kb_id).items():
        row = found.pop(chat_id, None) or ChatRow(
            chat_id=chat_id, title=chats.title_of(turn.text), updated_at=to_iso(ctx.now())
        )
        now.append(row.model_copy(update={"running": True}))
    return ChatList(chats=[*now, *found.values()])


class ChatGetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chat_id: str = Field(max_length=100)


class ChatTurn(BaseModel):
    user: str
    text: str
    tools: list[str]
    views: list[dict[str, Any]]
    stopped: str
    """``done``, ``limit`` or ``failed`` (an error, or a stop)."""
    total_tokens: int


class ChatShown(BaseModel):
    turns: list[ChatTurn]
    running: ChatRunning | None
    """The turn that runs now: its events tell the rest."""


@command("runtime.chat_get", params=ChatGetParams, result=ChatShown, read_only=True)
def chat_get(ctx: CallContext, params: ChatGetParams) -> ChatShown:
    """One conversation as the user saw it, to go on with it. For the user only."""
    ctx.require_user("reading the conversations")
    assert ctx.kb is not None  # needs_kb
    kb_id = ctx.kb.kb_id
    running = _running(ctx, kb_id).get(params.chat_id)
    found = chats.turns(ctx.home.kb_dir(kb_id), params.chat_id)
    if running and any(turn["job_id"] == running.job_id for turn in found):
        running = None  # it just ended: its turn is in the file
    shown = [ChatTurn(**{k: turn[k] for k in ChatTurn.model_fields}) for turn in found]
    return ChatShown(turns=shown, running=running)
