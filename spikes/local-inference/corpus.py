"""Read the synthetic corpora (standard library only for the ground truth) and cache text.

S lives in tests/fixtures/corpora/, M in benchmarks/.cache/corpora/ (generate it with
`uv run python -m benchmarks.corpusgen --corpus <c> --size M` from the repository root).
"""

from __future__ import annotations

import email
import gzip
import hashlib
import json
from email import policy
from functools import lru_cache
from pathlib import Path

from common import CACHE, ROOT

CORPORA = ("sirh", "household", "labo")


def corpus_dir(corpus: str, size: str) -> Path:
    if size == "S":
        return ROOT / "tests" / "fixtures" / "corpora" / f"{corpus}-S"
    return ROOT / "benchmarks" / ".cache" / "corpora" / f"{corpus}-{size}-s42"


@lru_cache(maxsize=8)
def truth(corpus: str, size: str) -> dict:
    path = corpus_dir(corpus, size) / "ground_truth.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def extractable(corpus: str, size: str) -> list[dict]:
    return [
        d for d in truth(corpus, size)["documents"] if not d["expected_failure"] and d["has_text"]
    ]


def _order(doc: dict) -> str:
    return hashlib.sha256(("poc3:" + doc["path"]).encode()).hexdigest()


def sample(corpus: str, size: str, count: int) -> list[dict]:
    """Deterministic sample, proportional by ground-truth type; all of it when count is 0."""
    docs = sorted(extractable(corpus, size), key=_order)
    if not count or count >= len(docs):
        return docs
    by_type: dict[str, list[dict]] = {}
    for d in docs:
        by_type.setdefault(d["type"], []).append(d)
    picked: list[dict] = []
    for name in sorted(by_type):
        group = by_type[name]
        picked += group[: max(1, round(count * len(group) / len(docs)))]
    return sorted(picked, key=_order)  # any prefix is a random subset


def _eml(path: Path) -> str:
    message = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    head = [f"{k}: {message[k]}" for k in ("From", "To", "Cc", "Date", "Subject") if message[k]]
    body = message.get_body(preferencelist=("plain", "html"))
    return "\n".join(head) + "\n\n" + (body.get_content() if body else "")


def _extract(path: Path, fmt: str, converter) -> str:
    if fmt in ("txt", "md", "csv"):
        return path.read_text(encoding="utf-8-sig")
    if fmt == "eml":
        return _eml(path)
    return converter.convert(str(path)).text_content


def texts(corpus: str, size: str, docs: list[dict]) -> dict[str, str]:
    """path -> extracted text (whitespace-collapsed per line), cached on disk."""
    cache = CACHE / "text" / f"{corpus}-{size}.json.gz"
    store: dict[str, str] = {}
    if cache.exists():
        with gzip.open(cache, "rt", encoding="utf-8") as fh:
            store = json.load(fh)
    missing = [d for d in docs if d["content_id"] not in store]
    if missing:
        from markitdown import MarkItDown

        converter = MarkItDown()
        tree = corpus_dir(corpus, size) / "tree"
        for d in missing:
            raw = _extract(tree / d["path"], d["format"], converter)
            lines = (" ".join(line.split()) for line in raw.splitlines())
            store[d["content_id"]] = "\n".join(line for line in lines if line)
        cache.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(cache, "wt", encoding="utf-8") as fh:
            json.dump(store, fh)
    return {d["path"]: store[d["content_id"]] for d in docs}
