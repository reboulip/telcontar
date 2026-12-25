"""``doc.text``: the text of a document, by fragment, and the log of what left the machine.

The text is served as fragments (``extraction/fragments.py``). Without ``fragments`` the call walks
every fragment of the document in order; with ``fragments`` it walks the ones asked for (a fragment
id, its locator, or a native locator that a merged fragment covers). A call returns whole fragments
only, up to ``max_chars`` characters (always at least one) and a ``next_cursor`` to continue: the
text is never cut inside a fragment, and a full read is the loop until ``next_cursor`` is null.

The core decides here, not the facade (DEP-03): a call from an MCP runtime (actor ``mcp:<name>``,
or any name that is not local) sends text to a model, so each one is written to the ``egress``
table of ``state.db`` with the number of characters served. The CLI and the app read the text on
the same machine and log nothing. The decision, the masking and the delimiter are in
``safety/egress.py``.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.analysis import worklist
from telcontar.core.clock import now_iso
from telcontar.core.commands import command
from telcontar.core.commands.doc import find_row
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction import scans
from telcontar.core.extraction.fragments import Fragment, Fragmented, content_fragments
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.egress import LOCAL_ACTORS, serve

DEFAULT_MAX_CHARS = 40_000
"""About 10,000 tokens: under the default limit of a tool result in Claude Code (25,000 tokens)."""

SCAN_SECONDS = 20.0
"""How long a call reads scanned pages: some clients stop waiting for a tool after one minute."""


class DocTextParams(BaseModel):
    """``doc`` is a document id or a base-relative path (``/`` separated)."""

    model_config = ConfigDict(extra="forbid")

    doc: str
    fragments: list[str] | None = Field(
        default=None,
        description="Fragment ids or locators to read (`page=3`, `slide=2`); all when omitted.",
    )
    cursor: str | None = Field(default=None, description="The `next_cursor` of the last answer.")
    max_chars: int = Field(default=DEFAULT_MAX_CHARS, ge=1_000, le=200_000)


class FragmentText(BaseModel):
    fragment_id: str
    locator: str
    index: int
    text_hash: str
    tokens: int
    chars: int
    text: str


class DocText(BaseModel):
    doc_id: str
    uri: str
    """``file://`` address of the file: an answer that cites the document links to it."""
    content_id: str
    chars: int
    fragment_count: int
    fragments: list[FragmentText]
    next_cursor: str | None = None
    scanned_pages: list[int] = []
    """Pages read from an image by text recognition: a name or a figure there may be wrong."""


def live_row(kb: KnowledgeBase, doc: str) -> Any:
    """The row of a document whose file is in the folder."""
    row, _ = find_row(kb, doc)
    if row["missing_since"] is not None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{row['path']} is missing from the folder",
            "Scan the base again, or ask for a document that is still there.",
        )
    return row


def _select(fragmented: Fragmented, wanted: list[str] | None) -> list[Fragment]:
    if wanted is None:
        return list(fragmented.fragments)
    chosen: dict[int, Fragment] = {}
    unknown = []
    for name in wanted:
        hits = [
            f for f in fragmented.fragments if name in (f.fragment_id, f.locator) or name in f.units
        ]
        if not hits:
            unknown.append(name)
        for hit in hits:
            chosen[hit.seq] = hit
    if unknown:
        known = ", ".join(f.locator for f in fragmented.fragments[:20])
        raise TctError(
            ErrorCode.invalid_argument,
            f"no such fragment: {', '.join(unknown)}",
            f"The fragments of this document are: {known}.",
        )
    return [chosen[seq] for seq in sorted(chosen)]


def _start(cursor: str | None, content_id: str, total: int) -> int:
    if cursor is None:
        return 0
    head, _, number = cursor.rpartition(":")
    if head != content_id or not number.isdigit() or int(number) > total:
        raise TctError(
            ErrorCode.invalid_argument,
            "this cursor does not belong to this document, or the document changed",
            "Start again without a cursor.",
        )
    return int(number)


@command("doc.text", params=DocTextParams, result=DocText, read_only=True)
def doc_text(ctx: CallContext, params: DocTextParams) -> DocText:
    """The text of one document as whole fragments, a page at a time (logged for MCP runtimes)."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    row = live_row(kb, params.doc)
    model = scans.model_files(ctx.home, ctx.config)
    if left := scans.read_scans(kb, row["content_id"], ctx.write_lock(), model, SCAN_SECONDS):
        raise TctError(
            ErrorCode.job_running,
            f"{row['path']} is a scan: {left} pages are still to be read",
            "Ask again: the pages read so far are kept. An analysis reads them all.",
            {"scanned_pages_left": left},
        )
    fragmented = content_fragments(kb, row["content_id"], ctx.write_lock())
    if fragmented is None:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{row['path']} has no text: it changed since the last scan, or it cannot be read",
            "Scan the base again; `tct show` lists the failed marker, if any.",
        )
    candidates = _select(fragmented, params.fragments)
    first = _start(params.cursor, row["content_id"], len(candidates))
    page: list[Fragment] = []
    served = 0
    for fragment in candidates[first:]:
        if page and served + fragment.chars > params.max_chars:
            break
        page.append(fragment)
        served += fragment.chars
    last = first + len(page)
    texts = serve(ctx, kb, row, fragmented, page)
    if ctx.actor not in LOCAL_ACTORS:  # a model read it: that uses up an offer of its worklist
        with ctx.write_lock():
            ids = [f.fragment_id for f in page]
            at = now_iso(ctx.engine.clock)
            worklist.count_read(kb, row["doc_id"], row["content_id"], ids, at)
    return DocText(
        doc_id=row["doc_id"],
        uri=(kb.root / row["path"]).as_uri(),
        content_id=row["content_id"],
        chars=len(fragmented.text),
        fragment_count=len(fragmented.fragments),
        fragments=[
            FragmentText(
                fragment_id=f.fragment_id,
                locator=f.locator,
                index=f.seq,
                text_hash=f.text_hash,
                tokens=f.tokens,
                chars=f.chars,
                text=text,
            )
            for f, text in zip(page, texts, strict=True)
        ],
        next_cursor=f"{row['content_id']}:{last}" if last < len(candidates) else None,
        scanned_pages=scans.scanned_pages(kb, row["content_id"]),
    )
