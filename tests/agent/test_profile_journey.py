"""The journey "prepare a profile" (#90): a checked draft reaches the app, the user saves it, and the
next analysis may write its new type, on a document already analysed too."""

from __future__ import annotations

from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.commands.chat import CHAT_ACTOR
from telcontar.core.errors import ErrorCode, TctError
from tests.agent.conftest import KEY
from tests.agent.test_analysis import generic, provider
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, Step, Turn

__all__ = ["generic", "provider"]
BAD = {"id": "home", "extends": "generic", "document_types": [{"id": "Not An Id"}]}
GOOD = {"id": "home", "extends": "generic", "document_types": [{"id": "quote", "label": "Quote"}]}
GUIDE = "A quote gives a price before any order."


def assistant(turn: Turn) -> Step | str:
    drafts = [value for name, value in turn.results if name == "profile_draft"]
    if not drafts:
        return "profile_draft", {}
    if len(drafts) == 1:
        shipped = drafts[0]["file"]["header"]
        return "profile_draft", {"header": {**shipped, **BAD}, "body": GUIDE}
    if not drafts[-1]["check"]["valid"]:
        return "profile_draft", {
            "header": {**drafts[0]["file"]["header"], **GOOD},
            "body": GUIDE,
        }
    return FINAL_TEXT


async def analysed(client: InProcessClient, kb: str, **selection: str) -> dict[str, Any]:
    started = await client.call("kb.analyze", {"kb": kb, "selection": selection})
    return dict((await client.job_wait(started["job_id"]))["result"])


async def write_types(client: InProcessClient, kb: str, worklist: str, kind: str) -> None:
    batch = await client.call("worklist.next", {"kb": kb, "worklist_id": worklist})
    for item in batch["items"]:
        how = {"source": batch["source"], "confidence": 0.8, "producer": batch["producer"]}
        fields = {n: {"value": kind if n == "type" else "x", **how} for n in item["fields"]}
        wire = {"kb": kb, "doc": item["doc_id"], "fields": fields}
        await client.engine.call("doc.set_metadata", wire, actor=CHAT_ACTOR)


async def test_a_checked_draft_waits_for_the_user_and_the_next_analysis_uses_it(
    client: InProcessClient, generic: str, provider: Any
) -> None:
    first = await analysed(client, generic)
    assert first["items"] == 2
    await write_types(client, generic, first["worklist_id"], "report")

    with FakeLLM(assistant, key=KEY) as fake:
        provider(fake)
        started = await client.call("runtime.chat", {"kb": generic, "prompt": "profile"})
        done = await client.job_wait(started["job_id"])
        assert done["state"] == "succeeded", done["error"]
    kept = await client.call("runtime.chat_get", {"kb": generic, "chat_id": started["chat_id"]})
    (shown,) = kept["turns"][-1]["views"]  # the refused draft is not offered
    assert shown["view"] == "profile" and shown["draft"]["body"] == GUIDE

    now = await client.call("profile.get", {"kb": generic})
    assert now["profile"] == "generic"  # nothing is written by the assistant
    assert shown["draft"]["digest"] == now["digest"]
    wire = {"kb": generic, **shown["draft"]}
    with pytest.raises(TctError) as caught:
        await client.engine.call("profile.save", wire, actor=CHAT_ACTOR)
    assert caught.value.code == ErrorCode.approval_required
    await client.call("profile.save", wire)

    with pytest.raises(TctError) as caught:  # an old draft never replaces a file changed since
        await client.call("profile.save", wire)
    assert (caught.value.data or {})["reason"] == "stale_digest"

    again = await analysed(client, generic, reproduce_by="*tct-analyse-document@*")
    assert again["items"] == 2
    await write_types(client, generic, again["worklist_id"], "quote")
    for doc in (await client.call("doc.list", {"kb": generic}))["items"]:
        got = await client.call("doc.get", {"kb": generic, "doc": doc["doc_id"]})
        assert got["fields"]["type"]["value"] == "quote"
