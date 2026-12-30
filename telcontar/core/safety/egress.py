"""The egress decision (DEP-03): what ``doc.text`` may hand to a runtime, logged per fragment.

``serve`` is called for every page of fragments ``doc.text`` is about to return. A local actor (the
CLI, the app, the daemon itself) reads on this machine: it gets the raw text and nothing is logged.
Any other actor is a runtime that sends text to a model, so the call goes through these checks, in
order, and every fragment gets one row in the ``egress`` table whatever the outcome:

1. ``local_only`` (user config or ``kb.toml``, the stricter wins) refuses any runtime the user did
   not declare local in ``[egress] local_runtimes``;
2. ``allowlist_dirs`` (``kb.toml``) refuses a document outside the listed folders;
3. when ``[sensitivity] enabled``: the Purview label of the live file (an unreadable file with a rule
   that acts is ``label_unreadable``), then personal data per class. E-mails, phones and IBANs are
   found by pattern. Persons come from the spans analysis precomputed; a person rule that masks or
   blocks with no spans fails closed (``pii_unchecked``). A label rule ``mask`` masks every class.

A refusal is ``egress_blocked`` with the reason in ``data`` and in the row. It is computed on each
call and never stored on the document, so changing the policy takes effect at once. Served text is
wrapped in the untrusted-content delimiter, after masking.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any

from telcontar.core.clock import now_iso
from telcontar.core.context import EMBEDDED_ACTORS, CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction.embedded import read_labels
from telcontar.core.extraction.fragments import Fragment, Fragmented, content_fragments
from telcontar.core.extraction.scans import scanned_pages
from telcontar.core.extraction.text import _cache_path  # pyright: ignore[reportPrivateUsage]
from telcontar.core.safety import pii
from telcontar.core.safety.delimiter import wrap_untrusted
from telcontar.core.userconfig import UserConfig

LOCAL_ACTORS = frozenset({"in-process", "cli", "app", "daemon"})
"""Actors that read on this machine and send nothing out. Any other name is logged: the name is
chosen by the client, so the safe default is to log what is not known to be local. The embedded
runtime of Phase 37 must not call as ``app``."""

_REGEX_CLASSES = ("email", "phone", "iban")


def _in_allowlist(path: str, folders: tuple[str, ...]) -> bool:
    fold = str.casefold if sys.platform == "win32" else str
    where = fold(path)
    for folder in folders:
        prefix = fold(folder.strip("/"))
        if not prefix or where == prefix or where.startswith(prefix + "/"):
            return True
    return False


def _label(kb: Any, row: Any) -> str | None:
    with (kb.root / row["path"]).open("rb") as stream:
        return read_labels(stream)


def text_withheld(ctx: CallContext, kb: Any) -> bool:
    """True when local-only mode keeps this caller from receiving any document text (so ``search``
    leaves its snippets out). A local actor, and a runtime the user declared local, always get them."""
    return _withheld(ctx.actor, ctx.config, kb)


def _withheld(actor: str, config: UserConfig, kb: Any) -> bool:
    if actor in LOCAL_ACTORS or actor in config.egress.local_runtimes:
        return False
    return "local_only" in (config.egress.mode, kb.settings.egress_mode)


def decide(
    actor: str, config: UserConfig, kb: Any, row: Any, fragmented: Fragmented, page: list[Fragment]
) -> tuple[list[str], str, str | None]:
    """The decision of ``serve`` for ``actor``, without logging anything (``analyze`` uses it to
    leave out a document the runtime could not read). A local actor is always allowed."""
    if actor in LOCAL_ACTORS:
        return [fragmented.text_of(f) for f in page], "allowed", None
    return _decide(actor, config, kb, row, fragmented, page, actor in config.egress.local_runtimes)


def _decide(
    actor: str,
    config: UserConfig,
    kb: Any,
    row: Any,
    fragmented: Fragmented,
    page: list[Fragment],
    local: bool,
) -> tuple[list[str], str, str | None]:
    """The texts to serve (masked), the decision (allowed, masked, blocked) and its reason."""
    texts = [fragmented.text_of(f) for f in page]
    refused, actions, reasons = _rules(actor, config, kb, row, local)
    if refused is not None:
        return texts, "blocked", refused
    acting = [cls for cls, action in actions.items() if action != "allow"]
    if not acting:
        return texts, "allowed", None
    people: list[pii.Span] | None = []
    if "person" in acting:
        people = pii.load_person_spans(_cache_path(kb, row["content_id"]).with_suffix(".pii.json"))
        if people is None:
            return texts, "blocked", "pii_unchecked"
    scanned = bool(scanned_pages(kb, row["content_id"]))
    served = []
    masked_classes: set[str] = set()
    for fragment, text in zip(page, texts, strict=True):
        spans = [s for s in pii.find(text, scanned) if s.cls in acting]
        for person in people or []:
            start, end = max(person.start, fragment.start), min(person.end, fragment.end)
            if start < end:
                spans.append(pii.Span("person", start - fragment.start, end - fragment.start))
        spans = pii.disjoint(spans)
        for span in spans:
            if actions[span.cls] == "block":
                return texts, "blocked", f"pii:{span.cls}"
        masked_classes.update(span.cls for span in spans)
        served.append(pii.mask(text, spans))
    if masked_classes:
        reasons.append("pii:" + ",".join(sorted(masked_classes)))
    return served, ("masked" if served != texts else "allowed"), ";".join(reasons) or None


def _rules(
    actor: str, config: UserConfig, kb: Any, row: Any, local: bool
) -> tuple[str | None, dict[str, str], list[str]]:
    """What the settings say of a document before its content is read: the reason to refuse it, the
    action for each class of personal data, and the reasons to log."""
    if not local and _withheld(actor, config, kb):
        return "local_only", {}, []
    folders = kb.settings.allowlist_dirs
    if folders and not _in_allowlist(row["path"], folders):
        return "allowlist", {}, []
    rules = config.sensitivity
    if not rules.enabled:
        return None, {}, []
    actions = {cls: getattr(rules.pii, cls) or rules.default for cls in pii.CLASSES}
    reasons: list[str] = []
    if rules.default != "allow" or any(a != "allow" for a in rules.labels.values()):
        try:
            label = _label(kb, row)
        except Exception:  # an unreadable file is not a file without a label
            return "label_unreadable", {}, []
        if label is not None:
            by_name = {name.casefold(): action for name, action in rules.labels.items()}
            action = by_name.get(label.casefold(), rules.default)
            if action == "block":
                return f"label:{label}", {}, []
            if action == "mask":
                actions = dict.fromkeys(pii.CLASSES, "mask")
                reasons.append(f"label:{label}")
    return None, actions, reasons


def serve(
    ctx: CallContext, kb: Any, row: Any, fragmented: Fragmented, page: list[Fragment]
) -> list[str]:
    """The text of each fragment of ``page`` as the actor may receive it (see the module doc)."""
    if ctx.actor in LOCAL_ACTORS:
        return [fragmented.text_of(f) for f in page]
    local = ctx.actor in ctx.config.egress.local_runtimes
    texts, decision, reason = _decide(ctx.actor, ctx.config, kb, row, fragmented, page, local)
    blocked = decision == "blocked"
    sent = [
        (f.fragment_id, 0 if blocked else len(text)) for f, text in zip(page, texts, strict=True)
    ]
    _log(ctx, kb, row, local, decision, reason, sent)
    if blocked:
        raise _refusal(ctx, row, reason)
    return [wrap_untrusted(text) for text in texts]


def passage_allowed(ctx: CallContext, kb: Any, row: Any, fragment_id: str, chars: int) -> bool:
    """Whether ``search`` may show ``chars`` characters of this fragment to the actor, and log it.
    Only when ``serve`` would give the whole fragment unmasked: a piece of a text is not masked."""
    if ctx.actor in LOCAL_ACTORS:
        return True
    local = ctx.actor in ctx.config.egress.local_runtimes
    refused, actions, _ = _rules(ctx.actor, ctx.config, kb, row, local)
    if refused is not None:
        return False
    if any(action != "allow" for action in actions.values()):
        found = content_fragments(kb, row["content_id"], ctx.write_lock())
        page = [f for f in found.fragments if f.fragment_id == fragment_id] if found else []
        if not found or not page:
            return False
        if _decide(ctx.actor, ctx.config, kb, row, found, page, local)[1] != "allowed":
            return False
    _log(ctx, kb, row, local, "allowed", "search", [(fragment_id, chars)])
    return True


def serve_image(
    ctx: CallContext,
    kb: Any,
    row: Any,
    page: int,
    read: Callable[[], str | None],
    people: Callable[[str], list[Any] | None],
) -> None:
    """Allow or refuse to give the image of a page to the actor, and log it. An image cannot be
    masked: ``mask`` refuses too. ``read`` gives the text seen in the image and ``people`` the persons
    named in a text; ``None`` from either means "not checked", and refuses."""
    if ctx.actor in LOCAL_ACTORS:
        return
    local = ctx.actor in ctx.config.egress.local_runtimes
    reason, actions, _ = _rules(ctx.actor, ctx.config, kb, row, local)
    acting = {cls for cls, action in actions.items() if action != "allow"}
    if reason is None and acting:
        text = read()
        named = people(text) if text and "person" in acting else []
        if text is None or named is None:
            reason = "pii_unchecked"
        else:
            found = {span.cls for span in pii.find(text, scanned=True)}
            found |= {"person"} if named else set()
            if found & acting:
                reason = "pii:" + ",".join(sorted(found & acting))
    decision = "allowed" if reason is None else "blocked"
    _log(ctx, kb, row, local, decision, reason, [(f"{row['content_id']}#image={page}", 0)])
    if reason is not None:
        raise _refusal(ctx, row, reason)


def _log(
    ctx: CallContext,
    kb: Any,
    row: Any,
    local: bool,
    decision: str,
    reason: str | None,
    sent: list[tuple[str, int]],
) -> None:
    """One row per ``(fragment id, characters)``."""
    at = now_iso(ctx.engine.clock)
    destination = (
        "local_runtime"
        if local
        else "embedded_runtime"
        if ctx.actor in EMBEDDED_ACTORS
        else "runtime_llm"
    )
    with ctx.write_lock(), kb.state.transaction() as conn:
        conn.executemany(
            "INSERT INTO egress(at, actor, destination, doc_id, content_id, chars, decision, "
            "fragment_id, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    at,
                    ctx.actor,
                    destination,
                    row["doc_id"],
                    row["content_id"],
                    chars,
                    decision,
                    fragment_id,
                    reason,
                )
                for fragment_id, chars in sent
            ],
        )


def _refusal(ctx: CallContext, row: Any, reason: str | None) -> TctError:
    return TctError(
        ErrorCode.egress_blocked,
        f"the text of {row['path']} may not be sent to {ctx.actor} ({reason})",
        "Read it on this machine, or change the egress and sensitivity settings.",
        {"reason": reason},
    )
