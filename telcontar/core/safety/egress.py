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
from typing import Any

from telcontar.core.clock import now_iso
from telcontar.core.context import EMBEDDED_ACTORS, CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction.embedded import read_labels
from telcontar.core.extraction.fragments import Fragment, Fragmented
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
    if not local and _withheld(actor, config, kb):
        return texts, "blocked", "local_only"
    folders = kb.settings.allowlist_dirs
    if folders and not _in_allowlist(row["path"], folders):
        return texts, "blocked", "allowlist"
    rules = config.sensitivity
    if not rules.enabled:
        return texts, "allowed", None
    actions = {cls: getattr(rules.pii, cls) or rules.default for cls in pii.CLASSES}
    reasons: list[str] = []
    if rules.default != "allow" or any(a != "allow" for a in rules.labels.values()):
        try:
            label = _label(kb, row)
        except Exception:  # an unreadable file is not a file without a label
            return texts, "blocked", "label_unreadable"
        if label is not None:
            by_name = {name.casefold(): action for name, action in rules.labels.items()}
            action = by_name.get(label.casefold(), rules.default)
            if action == "block":
                return texts, "blocked", f"label:{label}"
            if action == "mask":
                actions = dict.fromkeys(pii.CLASSES, "mask")
                reasons.append(f"label:{label}")
    acting = [cls for cls, action in actions.items() if action != "allow"]
    if not acting:
        return texts, "allowed", None
    people: list[pii.Span] | None = []
    if "person" in acting:
        people = pii.load_person_spans(_cache_path(kb, row["content_id"]).with_suffix(".pii.json"))
        if people is None:
            return texts, "blocked", "pii_unchecked"
    served = []
    masked_classes: set[str] = set()
    for fragment, text in zip(page, texts, strict=True):
        spans = [s for s in pii.find(text) if s.cls in acting]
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


def serve(
    ctx: CallContext, kb: Any, row: Any, fragmented: Fragmented, page: list[Fragment]
) -> list[str]:
    """The text of each fragment of ``page`` as the actor may receive it (see the module doc)."""
    if ctx.actor in LOCAL_ACTORS:
        return [fragmented.text_of(f) for f in page]
    local = ctx.actor in ctx.config.egress.local_runtimes
    texts, decision, reason = _decide(ctx.actor, ctx.config, kb, row, fragmented, page, local)
    blocked = decision == "blocked"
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
                    0 if blocked else len(text),
                    decision,
                    fragment.fragment_id,
                    reason,
                )
                for fragment, text in zip(page, texts, strict=True)
            ],
        )
    if blocked:
        raise TctError(
            ErrorCode.egress_blocked,
            f"the text of {row['path']} may not be sent to {ctx.actor} ({reason})",
            "Read it on this machine, or change the egress and sensitivity settings.",
            {"reason": reason},
        )
    return [wrap_untrusted(text) for text in texts]
