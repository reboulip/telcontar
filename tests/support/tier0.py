"""Fakes for the tier-0 tests: a tiny pinned model on disk and ONNX sessions that need no weights."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from telcontar.core.home import TctHome
from telcontar.core.inference import store
from telcontar.core.inference.manifest import ModelEntry, ModelFile
from telcontar.core.inference.gliner import SPECIAL

PAYLOADS = {"onnx/a.onnx": b"alpha" * 20, "tokenizer.json": b"{}"}
LABELS = {
    "person": "person",
    "organization": "organisation",
    "date": "date",
    "email address": "email",
}


def tiny_entry(key: str = "tiny", tasks: tuple[str, ...] = ("entities", "pii")) -> ModelEntry:
    """A manifest entry whose two files are a few bytes: pull and verify work in milliseconds."""
    return ModelEntry(
        key=key,
        version=2,
        arch="gliner2-boundary",
        tasks=list(tasks),
        repo="acme/tiny-model",
        revision="a" * 40,
        licence="apache-2.0",
        publisher="Acme",
        base_model="acme/base",
        base_publisher="Acme",
        chinese_origin=False,
        quantisation="none",
        provenance="test",
        docs_per_s=1.0,
        ram_mb=1,
        files=[
            ModelFile(path=path, size=len(data), sha256=hashlib.sha256(data).hexdigest())
            for path, data in PAYLOADS.items()
        ],
        labels=LABELS,
        thresholds={"person": 0.5, "organisation": 0.5, "date": 0.5, "email": 0.5},
    )


def make_mirror(root: Path, entry: ModelEntry, payloads: dict[str, bytes] | None = None) -> str:
    """A ``file://`` mirror laid out like Hugging Face; returns its URL."""
    for path, data in (payloads or PAYLOADS).items():
        target = root / entry.repo / "resolve" / entry.revision / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return root.as_uri()


def install(home: TctHome, entry: ModelEntry) -> None:
    for path, data in PAYLOADS.items():
        target = store.file_path(home, entry, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


class FakeTokenizer:
    """Every special token and word is one id; the id of a word is stable."""

    def __init__(self, missing: str | None = None) -> None:
        self.known = {name: 1000 + i for i, name in enumerate(SPECIAL) if name != missing}

    def encode(self, token: str, add_special_tokens: bool = False) -> Any:
        ids = (
            [self.known[token]]
            if token in self.known
            else []
            if token in SPECIAL
            else [2 + sum(map(ord, token)) % 900]
        )
        return type("Encoding", (), {"ids": ids})()


class FakeEncoder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def run(self, names: Any, feeds: dict[str, Any]) -> list[Any]:
        self.calls.append(feeds)
        length = feeds["input_ids"].shape[1]
        return [np.zeros((1, length, 4), dtype=np.float32)]


class FakeBoundary:
    """One candidate per word. ``hits`` maps ``(label index, word index)`` to a logit; ``null``
    lists the label indexes the model abstains for."""

    def __init__(
        self,
        hits: dict[tuple[int, int], float],
        null: tuple[int, ...] = (),
        window: int | None = None,
    ) -> None:
        self.hits, self.null, self.window = hits, null, window
        self.windows = 0

    def run(self, names: Any, feeds: dict[str, Any]) -> list[Any]:
        words = feeds["token_states"].shape[1]
        labels = feeds["query_states"].shape[1]
        logits = np.full((1, labels, words), -9.0, dtype=np.float32)
        if self.window is None or self.windows == self.window:
            for (q, w), value in self.hits.items():
                if w < words:
                    logits[0, q, w] = value
        self.windows += 1
        index = np.zeros((1, labels, words, 2), dtype=np.int64)
        index[..., 0] = np.arange(words)
        index[..., 1] = np.arange(words) + 1
        null = np.full((1, labels), -9.0, dtype=np.float32)
        for q in self.null:
            null[0, q] = 9.0
        return [logits, index, np.ones((1, labels, words), dtype=bool), null]


class FakeDecide:
    def __init__(self, logits: list[float]) -> None:
        self.logits = logits
        self.feeds: dict[str, Any] = {}

    def run(self, names: Any, feeds: dict[str, Any]) -> list[Any]:
        self.feeds = feeds
        return [np.array([self.logits], dtype=np.float32)]


Maker = Callable[..., Any]
