"""The text of scanned pages: images, and the pages of a PDF with no text layer (ADR-45).

``read_scans`` reads them in the reader process, one page at a time, and puts their text in the cached
text of the content: fragments, search and analysis then work as for any document. The text of each
page is kept as soon as it is read (``<hex>.ocr.json`` next to the cached text), so a call that
stops goes on later from there, and a page is never read twice, even one where nothing was found.

shortcut: a page with a text layer is never read, even a poor layer or a stamp over a scan; compare the
layer with the image if users meet such files.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from telcontar.core.errors import TctError
from telcontar.core.extraction import process
from telcontar.core.extraction.formats import IMAGE_SUFFIXES, ExtractionFailed
from telcontar.core.extraction.text import (
    _cache_path,  # pyright: ignore[reportPrivateUsage]
    _suffix,  # pyright: ignore[reportPrivateUsage]
    content_text,
)
from telcontar.core.home import TctHome
from telcontar.core.ids import hash_stream
from telcontar.core.inference import store
from telcontar.core.inference.manifest import load_manifest
from telcontar.core.inference.routing import route
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.userconfig import UserConfig

PAGE_TIMEOUT = 180.0
"""Seconds for one page. A page that takes more counts as a page with no text."""


def model_files(home: TctHome, config: UserConfig) -> list[str] | None:
    """The files of the recognition model, or ``None``: not installed, or switched off."""
    key = route("ocr", config, home).model
    if key is None:
        return None
    entry = load_manifest()[key]
    return [str(store.file_path(home, entry, file)) for file in entry.files]


def _sidecar(kb: Any, content_id: str) -> Any:
    return _cache_path(kb, content_id).with_suffix(".ocr.json")


def _load(path: Any) -> dict[str, Any]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return {"count": int(found["count"]), "pages": dict(found["pages"])}
    except OSError, ValueError, KeyError, TypeError:
        return {"count": 0, "pages": {}}


def scanned_pages(kb: Any, content_id: str) -> list[int]:
    """The pages whose text comes from an image: it may hold mistakes."""
    pages = _load(_sidecar(kb, content_id))["pages"]
    return sorted(int(number) for number, text in pages.items() if (text or "").strip())


def read_scans(
    kb: Any,
    content_id: str,
    lock: AbstractContextManager[Any],
    model: list[str] | None,
    seconds: float | None = None,
    check: Callable[[], None] = lambda: None,
    retry: bool = False,
) -> int:
    """Read the scanned pages of a content and return how many are left (0: all are read, or there is
    nothing to read). ``seconds``: start no new page after that time. ``check`` runs before each
    page: it raises to stop. ``retry``: read again the pages whose reading failed."""
    rows = kb.state.query(
        "SELECT path FROM documents WHERE content_id = ? AND missing_since IS NULL AND ignored = 0 "
        "ORDER BY doc_id",
        (content_id,),
    )
    paths = [row["path"] for row in rows]
    if model is None or not paths or _suffix(paths[0]) not in IMAGE_SUFFIXES | {".pdf"}:
        return 0
    text = content_text(kb, content_id, lock)
    if text is None:
        return 0
    layer = text.split("\f")[:-1] if "\f" in text else []
    sidecar = _sidecar(kb, content_id)
    done = _load(sidecar)
    if retry:
        done["pages"] = {n: page for n, page in done["pages"].items() if page is not None}
    count = len(layer) or done["count"]

    def left() -> list[int]:  # with no page count yet, the first page gives it
        blank = [n for n in range(1, (count or 1) + 1) if not layer or not layer[n - 1].strip()]
        return [n for n in blank if str(n) not in done["pages"]]

    if left():
        end = None if seconds is None else time.monotonic() + seconds
        for path in paths:
            try:
                opened = kb.source().open(path)
            except OSError, TctError:
                continue
            try:
                with opened as stream:
                    if f"sha256:{hash_stream(stream)}" != content_id:
                        continue
                    while pages := left():
                        check()
                        if end is not None and time.monotonic() > end:
                            return len(pages)
                        try:
                            found, count = process.read_scan(
                                stream, _suffix(path), pages[0], model, PAGE_TIMEOUT
                            )
                            found = found.replace("\f", " ")
                        except ExtractionFailed:  # do not try this page at each reading
                            found, count = None, count or 1
                        done["count"] = count
                        done["pages"][str(pages[0])] = found
                        write_atomic(sidecar, json.dumps(done, ensure_ascii=False).encode("utf-8"))
                    break
            except OSError:  # the file became unreadable: another copy may do
                continue
    if left():
        return 0  # no live file has this content any more
    whole = layer or [""] * count
    merged = "".join(
        (page if page.strip() else done["pages"].get(str(n)) or "") + "\f"
        for n, page in enumerate(whole, start=1)
    )
    if merged.strip() and merged != text:
        # The names found before were those of the text without these pages: forget them first, so the
        # sensitivity rules refuse the document until an analysis looks for names again.
        write_atomic(_cache_path(kb, content_id).with_suffix(".pii.json"), b"")
        write_atomic(_cache_path(kb, content_id), merged.encode("utf-8", errors="replace"))
    return 0
