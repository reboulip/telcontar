"""``doc.image``: one page of a PDF or of an image file, as a JPEG for a model that sees.

An image cannot be masked. So when a sensitivity rule masks or blocks a class of personal data, the
image is read first by the local text recognition (ADR-45), and it is refused when the text holds such
data, or when it cannot be checked (no recognition model, or no model for the names). The decision
is in ``safety/egress.py`` and one row of the ``egress`` table says what left.

Limit: the check reads text. A face, a signature or handwriting is not seen by it.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from telcontar.core.analysis.stages import LocalStages
from telcontar.core.commands import command
from telcontar.core.commands.doc_text import live_row
from telcontar.core.context import CallContext
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction import process, scans
from telcontar.core.extraction.formats import IMAGE_SUFFIXES, NO_PAGE, ExtractionFailed
from telcontar.core.extraction.text import _suffix  # pyright: ignore[reportPrivateUsage]
from telcontar.core.ids import hash_stream
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.egress import serve_image

TIMEOUT = 45.0


class DocImageParams(BaseModel):
    """``doc`` is a document id or a base-relative path (``/`` separated)."""

    model_config = ConfigDict(extra="forbid")

    doc: str
    page: int = Field(default=1, ge=1)


class DocImage(BaseModel):
    doc_id: str
    uri: str
    content_id: str
    page: int
    pages: int
    mime: str = "image/jpeg"
    width: int
    height: int


class DocImageData(DocImage):
    data: str
    """The JPEG, in base 64."""


@command("doc.image", params=DocImageParams, result=DocImageData, read_only=True)
def doc_image(ctx: CallContext, params: DocImageParams) -> DocImageData:
    """One page of a PDF, or of a PNG, JPEG or TIFF file, as an image (logged for MCP runtimes)."""
    kb = ctx.kb
    if not isinstance(kb, KnowledgeBase):
        raise TctError(ErrorCode.internal, "an open base has an unexpected type")
    row = live_row(kb, params.doc)
    path, page = row["path"], params.page
    suffix = _suffix(path)
    if suffix not in IMAGE_SUFFIXES | {".pdf"}:
        raise TctError(
            ErrorCode.invalid_argument,
            f"{path} has no page image: only PDF, PNG, JPEG and TIFF files do",
            "Read its text with doc_text.",
        )
    with kb.source().open(path) as stream:
        if f"sha256:{hash_stream(stream)}" != row["content_id"]:
            raise TctError(
                ErrorCode.invalid_argument, f"{path} changed since the last scan", "Scan the base."
            )

        def read() -> str | None:
            model = scans.model_files(ctx.home, ctx.config)
            if model is None:
                return None
            try:
                return process.read_scan(stream, suffix, page, model, TIMEOUT)[0]
            except ExtractionFailed:
                return None

        try:
            data, width, height, pages = process.read_image(stream, suffix, page, TIMEOUT)
        except ExtractionFailed as failure:
            why = f"has no page {page}" if failure.reason == NO_PAGE else "cannot be shown"
            raise TctError(ErrorCode.invalid_argument, f"{path} {why} ({failure.reason})") from None
        serve_image(ctx, kb, row, page, read, LocalStages(ctx.home, ctx.config).people)
    return DocImageData(
        doc_id=row["doc_id"],
        uri=(kb.root / path).as_uri(),
        content_id=row["content_id"],
        page=page,
        pages=pages,
        width=width,
        height=height,
        data=data,
    )
