"""``doc.text``: the extracted text of a document, and the log of what left the machine.

Phase 31 serves the whole text (fragments come in Phase 33). The core decides here, not the
facade (DEP-03): a call from an MCP runtime (actor ``mcp:<name>``, or any name that is not local) sends
text to a model, so each one is written to the ``egress`` table of ``state.db``. The CLI and the app read the text on the
same machine and log nothing. No policy refuses a call yet (``decision`` is always ``allowed``);
the sensitivity and local-only policies of Phase 33 add the refusals.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from telcontar.core.clock import now_iso
from telcontar.core.commands import command
from telcontar.core.commands.doc import find_row
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction.text import content_text
from telcontar.core.repository.base import KnowledgeBase

LOCAL_ACTORS = frozenset({"in-process", "cli", "app", "daemon"})
"""Actors that read on this machine and send nothing out. Any other name is logged: the name is
chosen by the client, so the safe default is to log what is not known to be local."""


class DocTextParams(BaseModel):
    """``doc`` is a document id or a base-relative path (``/`` separated)."""

    model_config = ConfigDict(extra="forbid")

    doc: str


class DocText(BaseModel):
    doc_id: str
    content_id: str
    chars: int
    text: str


@command("doc.text", params=DocTextParams, result=DocText, read_only=True)
def doc_text(ctx: CallContext, params: DocTextParams) -> DocText:
    """The whole extracted text of one document (logged when it goes to an MCP runtime)."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    row, _ = find_row(kb, params.doc)
    if row["missing_since"] is not None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{row['path']} is missing from the folder",
            "Scan the base again, or ask for a document that is still there.",
        )
    text = content_text(kb, row["content_id"], ctx.write_lock())
    if text is None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{row['path']} has no text: it changed since the last scan, or it cannot be read",
            "Scan the base again; `tct show` lists the failed marker, if any.",
        )
    if ctx.actor not in LOCAL_ACTORS:
        with ctx.write_lock(), kb.state.transaction() as conn:
            conn.execute(
                "INSERT INTO egress(at, actor, destination, doc_id, content_id, chars, decision) "
                "VALUES (?, ?, 'runtime_llm', ?, ?, ?, 'allowed')",
                (now_iso(ctx.engine.clock), ctx.actor, row["doc_id"], row["content_id"], len(text)),
            )
    return DocText(doc_id=row["doc_id"], content_id=row["content_id"], chars=len(text), text=text)
