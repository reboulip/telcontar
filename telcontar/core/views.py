"""The shared views: which command feeds each one, what it may do, and the tokens that prove who
asks.

A token is an HMAC that binds one scope, view, base and object for 12 hours. Its key is of this
process, so a restart voids it, except for ``link``: the daemon keeps that key with the port
(``use_link_key``), so a link in a conversation still opens after a restart. ``link`` goes in the
local page URL; ``bridge`` goes to the view of an MCP client in the result ``_meta`` and is what lets a view act for the user of a model's session.
``boot`` (60 s, used once) is in the URL ``tct app`` opens; the page trades it for an ``app``
token, bound to no base, that calls the commands of ``APP_METHODS`` as the user, and for a ``link``
token of view ``window`` that renews the session, also after a restart of the daemon.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

Scope = Literal["link", "bridge", "boot", "app"]
TTL_SECONDS = 12 * 3600
BOOT_TTL_SECONDS = 60
SESSION_TTL_SECONDS = 30 * 24 * 3600
"""The app's session, from its last renewal: an open page renews it every minute, so this is how long
the computer may sleep."""
_KEY = secrets.token_bytes(32)
_link_key = secrets.token_bytes(32)


def use_link_key(key: bytes) -> None:
    """Sign and check the ``link`` tokens with this key from now on."""
    global _link_key
    _link_key = key


@dataclass(frozen=True)
class Action:
    """A command a view may call, and the only arguments it may send to it."""

    method: str
    args: tuple[str, ...] = ()
    then: str | None = None
    """A command run right after, with the arguments it takes: approving a plan applies it."""
    read: bool = False
    """It only reads: it gets no ``via`` nor the view's target, and its result comes back as
    ``opened`` (a click in the subgraph view opens a record)."""


@dataclass(frozen=True)
class View:
    page: str
    load: str
    """The command that gives the view its data."""
    id_param: str | None
    load_params: Mapping[str, Any] = field(default_factory=dict)
    actions: Mapping[str, Action] = field(default_factory=dict)


VIEWS: dict[str, View] = {
    "plan": View(
        page="plan",
        load="plan.preview",
        id_param="plan_id",
        load_params={"limit": 5000},
        actions={
            "approve": Action("plan.approve", ("confirm_token",), then="plan.apply"),
            "amend": Action("plan.amend", ("revision", "remove", "retarget")),
            "reject": Action("plan.reject", ("revision", "note")),
        },
    ),
    "policy": View(
        page="plan",
        load="kb.policy",
        id_param="version",
        load_params={"effect": True},
        actions={
            "approve": Action("policy.approve", ("digest",)),
            "rename": Action("policy.approve", ("digest",), then="naming.apply"),
        },
    ),
    "taxonomy": View(
        page="taxonomy",
        load="kb.taxonomy",
        id_param=None,  # the id is "current": the view follows the newest version
        actions={"save": Action("taxonomy.save", ("taxonomy", "version", "status", "updated_at"))},
    ),
    "review": View(
        page="review",
        load="review.get",
        id_param="batch_id",
        load_params={"limit": 2000},
        actions={"decide": Action("review.decide", ("decisions",))},
    ),
    "capitalisation": View(
        page="review",
        load="capitalise.review",
        id_param=None,  # the id is "current"
        load_params={"limit": 2000},
        actions={"decide": Action("capitalise.decide", ("decisions",))},
    ),
    "dashboard": View(page="dashboard", load="kb.status", id_param=None),  # id "current"
    "subgraph": View(
        page="subgraph",
        load="graph.subgraph",
        id_param="seed",
        actions={
            "doc": Action("doc.get", ("doc",), read=True),
            "text": Action("doc.text", ("doc", "fragments"), read=True),
            "concept": Action("concept.get", ("concept",), read=True),
        },
    ),
    "bundles": View(
        page="review",
        load="bundle.review",
        id_param=None,  # the id is "current": the proposed bundles of the base
        load_params={"limit": 2000},
        actions={"decide": Action("bundle.decide", ("decisions",), then="bundle.apply")},
    ),
    "sheet": View(
        page="review",
        load="sheet.review",
        id_param=None,  # the id is "current"
        actions={"decide": Action("sheet.decide", ("decisions",))},
    ),
    "bundle": View(
        page="bundle",
        load="bundle.get",
        id_param="bundle_id",
        actions={
            "save": Action(
                "bundle.upsert", ("members", "relations", "status"), then="bundle.apply"
            ),
            "resolve": Action(
                "contradiction.resolve", ("id", "outcome", "winner", "justification")
            ),
        },
    ),
}


def _sign(payload: bytes, scope: object) -> str:
    key = _link_key if scope == "link" else _KEY
    return base64.urlsafe_b64encode(hmac.new(key, payload, hashlib.sha256).digest()).decode()


APP_METHODS = frozenset(
    {
        "kb.list", "kb.forget", "kb.open", "kb.init", "kb.migrate", "kb.scan", "kb.status", "kb.policy", "kb.taxonomy",
        "kb.log", "kb.set_lang", "plan.list", "plan.undo", "trash.list", "trash.restore",
        "trash.old", "trash.empty_old", "trash.remind", "graph.names",
        "job.status", "view.load", "view.act", "settings.get", "settings.save", "profile.get",
        "profile.save", "runtime.providers", "runtime.provider_set", "runtime.provider_remove", "runtime.key_set",
        "runtime.check", "runtime.chat", "runtime.answer", "runtime.chat_events", "runtime.chats",
        "runtime.chat_get", "kb.analyze", "runtime.serve", "job.cancel", "setup.facts", "setup.check", "setup.plan", "setup.apply",
        "update.check", "update.apply", "kb.allow_folders", "kb.pick_folder",
        "naming.survey", "naming.apply", "doc.by_hand", "doc.open", "doc.get", "kb.check_new", "logs.report", "doc.set_metadata",
    }
)  # fmt: skip
"""What the app page may call, as the user. Never ``trash.purge`` (it takes any batch):
``trash.empty_old`` deletes only what is over the age set for the base (ADR-47). Nor ``plan.approve`` or ``policy.approve`` directly: an approval
goes through ``view.act``, from the view that showed what is approved."""


def mint(
    scope: Scope, view: str, kb_id: str, obj_id: str, now: float, ttl: int = TTL_SECONDS
) -> str:
    claims = {"s": scope, "v": view, "kb": kb_id, "id": obj_id, "exp": int(now) + ttl}
    payload = base64.urlsafe_b64encode(json.dumps(claims, separators=(",", ":")).encode())
    return f"{payload.decode()}.{_sign(payload, scope)}"


def prove(payload: str, nonce: str) -> str:
    """Show the holder of a ``link`` token that this process knows its signature, without it: another
    program on the daemon's port cannot, so the page does not send it the token."""
    signature = _sign(payload.encode(), "link")
    return hmac.new(signature.encode(), nonce.encode(), hashlib.sha256).hexdigest()


def claims(token: str, now: float) -> dict[str, Any] | None:
    """What a valid token says, or ``None``: forged, damaged or expired."""
    payload, _, signature = token.partition(".")
    try:
        found = json.loads(base64.urlsafe_b64decode(payload.encode()))
        if not isinstance(found, dict):
            return None
        expected = _sign(payload.encode(), found.get("s"))  # the scope only picks the key
        if not hmac.compare_digest(signature.encode(), expected.encode()):
            return None
    except binascii.Error, ValueError, RecursionError:
        return None
    return found if found.get("exp", 0) > now else None


def check(token: str, scope: Scope, view: str, kb_id: str, obj_id: str, now: float) -> bool:
    found = claims(token, now)
    return found is not None and (found["s"], found["v"], found["kb"], found["id"]) == (
        scope,
        view,
        kb_id,
        obj_id,
    )
