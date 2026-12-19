"""``CallContext.person_or_chat``: who may give a human value (Gate G4, AL10)."""

from __future__ import annotations

from typing import Any

import pytest

from telcontar.core.context import EMBEDDED_CHAT_CLIENT, EMBEDDED_JOB_CLIENT, CallContext
from telcontar.core.errors import ErrorCode, TctError


def ctx(actor: str) -> CallContext:
    engine: Any = None  # person_or_chat reads only the actor
    return CallContext(engine=engine, kb=None, actor=actor)


@pytest.mark.parametrize("actor", ["cli", "app", "in-process"])
def test_a_person_is_the_user(actor: str) -> None:
    assert ctx(actor).person_or_chat("x", None) == "user"
    assert ctx(actor).person_or_chat("x", "elicitation") == "user"


@pytest.mark.parametrize(
    ("via", "who"), [("elicitation", "elicitation"), ("view", "view"), (None, "chat")]
)
def test_a_runtime_relays_a_form_a_view_or_the_chat(via: str | None, who: str) -> None:
    assert ctx("mcp:claude-code").person_or_chat("x", via) == who
    assert ctx(f"mcp:{EMBEDDED_CHAT_CLIENT}").person_or_chat("x", via) == who


@pytest.mark.parametrize("via", [None, "elicitation", "view"])
@pytest.mark.parametrize("actor", ["system", "daemon", f"mcp:{EMBEDDED_JOB_CLIENT}"])
def test_no_user_to_relay_is_refused(actor: str, via: str | None) -> None:
    with pytest.raises(TctError) as caught:
        ctx(actor).person_or_chat("x", via)
    assert caught.value.code == ErrorCode.approval_required
    assert caught.value.data["reason"] == "person_needed"
