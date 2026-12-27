"""Torch-free inference for the tier-0 models: GLiNER2.5 entities and the Decide classifier.

The prompt layout, word splitter, abstention rule and the "flat" overlap policy are ports of the
``gliner2`` 2.2.0 package (Apache-2.0): ``processor.py``, ``processing/word_splitter.py``,
``inference/overlap.py`` and ``models/boundary/engine.py`` (through the POC-3 spike).

``numpy``, ``onnxruntime`` and ``tokenizers`` are imported only inside the factories
(``entity_extractor``, ``classifier``), so importing this module is cheap. The classes take their
sessions and tokenizer as arguments: the tests give them fakes.
"""

from __future__ import annotations

import bisect
import functools
import re
import sys
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.inference import store
from telcontar.core.inference.manifest import ModelEntry, load_manifest

THREADS = 2
"""Intra-op threads of every session: the reference host has 2 vCPU."""

SPECIAL = (
    "[SEP_STRUCT]",
    "[SEP_TEXT]",
    "[P]",
    "[C]",
    "[E]",
    "[R]",
    "[L]",
    "[EXAMPLE]",
    "[OUTPUT]",
    "[DESCRIPTION]",
)
ENTITY_BUDGET = 384
"""Sub-tokens per window."""
MAX_WINDOWS = 12


@functools.cache
def _word_pattern() -> re.Pattern[str]:
    # Looping over 1.1 million code points takes ~0.5 s: do it once, when first needed.
    marks = "".join(
        chr(c) for c in range(sys.maxunicode + 1) if unicodedata.category(chr(c)).startswith("M")
    )
    word = rf"[\w{marks}‌‍]"
    return re.compile(
        rf"""(?:https?://[^\s]+|www\.[^\s]+)
        |[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{{2,}}
        |@[a-z0-9_]+
        |{word}+(?:[-_]{word}+)*
        |\S""",
        re.VERBOSE | re.IGNORECASE,
    )


def split_words(text: str) -> list[tuple[str, int, int]]:
    """Lower-cased words with their character span in ``text``."""
    return [(m.group().lower(), m.start(), m.end()) for m in _word_pattern().finditer(text)]


@dataclass(frozen=True)
class Span:
    """An entity found in a text: its kind, character span, score and surface text."""

    kind: str
    start: int
    end: int
    score: float
    text: str


def flat_spans(items: list[tuple[float, int, int, str]]) -> list[tuple[float, int, int, str]]:
    """The maximum-total-score set of non-overlapping ``(score, start, end, text)`` spans."""
    best: dict[tuple[int, int], tuple[float, int, int, str]] = {}
    for item in sorted(items, reverse=True):
        best.setdefault((item[1], item[2]), item)
    rows = sorted(best.values(), key=lambda r: (r[2], r[1]))
    ends = [r[2] for r in rows]
    table: list[tuple[float, tuple[int, ...]]] = [(0.0, ())]
    for i, row in enumerate(rows):
        previous = bisect.bisect_right(ends, row[1], 0, i)
        with_item = (table[previous][0] + row[0], table[previous][1] + (i,))
        table.append(max(table[i], with_item, key=lambda t: t[0]))
    return [rows[i] for i in table[-1][1]]


class _Encoder:
    """The prompt and token handling both architectures share."""

    def __init__(self, tokenizer: Any) -> None:
        self.tok = tokenizer
        self.ids = functools.lru_cache(maxsize=100_000)(
            lambda token: tuple(self.tok.encode(token, add_special_tokens=False).ids)
        )
        for name in SPECIAL:
            if len(self.ids(name)) != 1:
                raise ValueError(f"special token {name} is not in the tokenizer")

    def schema(self, task: str, labels: list[str], marker: str) -> tuple[list[int], list[int]]:
        tokens = ["(", "[P]", task, "("]
        for label in labels:
            tokens += [marker, label]
        tokens += [")", ")", "[SEP_TEXT]"]
        ids: list[int] = []
        marks: list[int] = []
        for index, token in enumerate(tokens):
            if token != "[SEP_TEXT]" and 4 <= index < 4 + 2 * len(labels) and index % 2 == 0:
                marks.append(len(ids))
            ids.extend(self.ids(token))
        return ids, marks

    @staticmethod
    def normalise(text: str) -> str:
        if not text:
            return "."
        return text if text.endswith((".", "!", "?")) else text + "."


class EntityExtractor(_Encoder):
    """GLiNER2.5 boundary architecture: encoder, boundary head and classifier head."""

    def __init__(self, tokenizer: Any, encoder: Any, boundary: Any, entry: ModelEntry) -> None:
        super().__init__(tokenizer)
        self.encoder = encoder
        self.boundary = boundary
        self.entry = entry

    def windows(
        self, words: list[tuple[str, int, int]], budget: int, overlap: int = 15
    ) -> Iterator[list[tuple[str, int, int]]]:
        """Cut a document into windows of at most ``budget`` sub-tokens, overlapping by words."""
        start = 0
        while start < len(words):
            used, end = 0, start
            while end < len(words) and used + len(self.ids(words[end][0])) <= budget:
                used += len(self.ids(words[end][0]))
                end += 1
            end = max(end, start + 1)
            yield words[start:end]
            if end >= len(words):
                break
            start = max(end - overlap, start + 1)

    def candidates(
        self, text: str, labels: list[str], floor: float = 0.2, max_windows: int = MAX_WINDOWS
    ) -> list[tuple[int, float, int, int, int]]:
        """``(label index, score, window, start, end)`` for each span at or above ``floor``;
        ``start`` and ``end`` are character offsets in ``text``."""
        import numpy as np

        text = self.normalise(text)
        prefix, marks = self.schema("entities", labels, "[E]")
        found = []
        for number, words in enumerate(self.windows(split_words(text), ENTITY_BUDGET)):
            if number >= max_windows:
                break
            if (
                len(words) < 2
            ):  # the boundary head fails on a one-word window (an empty text is ".")
                continue
            ids = list(prefix)
            firsts = []
            for word, _, _ in words:
                firsts.append(len(ids))
                ids.extend(self.ids(word) or self.ids("."))
            input_ids = np.array([ids], dtype=np.int64)
            hidden = self.encoder.run(
                None, {"input_ids": input_ids, "attention_mask": np.ones_like(input_ids)}
            )[0][0].astype(np.float32)
            logits, index, valid, null = self.boundary.run(
                ["pair_logits", "candidate_indices", "candidate_valid", "null_logits"],
                {
                    "token_states": hidden[firsts][None],
                    "text_mask": np.ones((1, len(words)), dtype=bool),
                    "query_states": hidden[marks][None],
                    "query_mask": np.ones((1, len(labels)), dtype=bool),
                },
            )
            scores = 1 / (1 + np.exp(-np.clip(logits[0], -50, 50)))  # clip: no overflow warning
            for q in range(len(labels)):
                if 1 / (1 + np.exp(-null[0][q])) > 0.5:  # the model abstains for this label
                    continue
                for c in np.nonzero(valid[0][q] & (scores[q] >= floor))[0]:
                    a, b = int(index[0][q][c][0]), int(index[0][q][c][1])
                    if 0 <= a < b <= len(words):
                        found.append(
                            (q, round(float(scores[q][c]), 4), number, words[a][1], words[b - 1][2])
                        )
        return found

    def extract(self, text: str, max_windows: int = MAX_WINDOWS) -> list[Span]:
        """The entities of ``text`` the manifest labels name, above each kind's threshold.

        Only the first ``max_windows`` windows are read; a caller that needs the whole text (the
        person spans of the egress policy) passes a bigger number."""
        labels = list(self.entry.labels)
        floor = min(self.entry.thresholds.values(), default=0.2)
        by_group: dict[tuple[int, int], list[tuple[float, int, int, str]]] = {}
        for q, score, window, start, end in self.candidates(text, labels, floor, max_windows):
            kind = self.entry.labels[labels[q]]
            if score >= self.entry.thresholds.get(kind, floor):
                by_group.setdefault((q, window), []).append((score, start, end, text[start:end]))
        spans: dict[tuple[str, int, int], Span] = {}
        for (q, _), items in by_group.items():
            kind = self.entry.labels[labels[q]]
            for score, start, end, surface in flat_spans(items):
                end = min(end, len(text))
                if start < end:
                    old = spans.get((kind, start, end))
                    if old is None or score > old.score:
                        spans[(kind, start, end)] = Span(kind, start, end, score, surface)
        return sorted(spans.values(), key=lambda s: (s.start, s.end, s.kind))


class Classifier(_Encoder):
    """GLiNER2.5 Decide, classification path only: one session, ids + marker positions -> logits."""

    def __init__(self, tokenizer: Any, model: Any, entry: ModelEntry) -> None:
        super().__init__(tokenizer)
        self.model = model
        self.entry = entry

    def classify(
        self,
        text: str,
        task: str,
        labels: list[str],
        descriptions: list[str] | None = None,
        budget: int = 512,
    ) -> list[float]:
        """One logit per label; the document is cut to ``budget`` sub-tokens."""
        import numpy as np

        prompt = task
        if descriptions:
            prompt += "".join(
                f" [DESCRIPTION] {label}: {desc}"
                for label, desc in zip(labels, descriptions, strict=True)
            )
        ids, marks = self.schema(prompt, labels, "[L]")
        used = 0
        for word, _, _ in split_words(self.normalise(text[: budget * 12])):
            sub = self.ids(word)
            if used + len(sub) > budget:
                break
            ids.extend(sub)
            used += len(sub)
        input_ids = np.array([ids], dtype=np.int64)
        out = self.model.run(
            None,
            {
                "input_ids": input_ids,
                "attention_mask": np.ones_like(input_ids),
                "marker_positions": np.array([marks], dtype=np.int64),
            },
        )[0]
        return [float(v) for v in out[0]]


# -- factories ------------------------------------------------------------------------------------


def _entry(key: str, arch: str) -> ModelEntry:
    entry = load_manifest().get(key)
    if entry is None or entry.arch != arch:
        raise TctError(
            ErrorCode.model_unavailable,
            f"{key!r} is not a {arch} model of the manifest",
            "Run `tct models list` for the models this version knows.",
            {"reason": "not_installed", "model": key},
        )
    return entry


def _ready(home: TctHome, entry: ModelEntry) -> None:
    if store.extras_missing():
        raise store.unavailable(
            "extra_missing",
            entry,
            f"the local extra is not installed (missing: {', '.join(store.extras_missing())})",
            'Install it: uv tool install "telcontar[local]".',
        )
    if store.missing_files(home, entry):
        raise store.unavailable(
            "not_installed",
            entry,
            f"model {entry.key} is not installed",
            "Run `tct models pull`.",
        )


def _session(path: Any) -> Any:
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = THREADS
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def _tokenizer(path: Any) -> Any:
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(path))
    tok.padding = tok.truncation = None
    return tok.compile()


def _file(home: TctHome, entry: ModelEntry, suffix: str) -> Any:
    name = next(f.path for f in entry.files if f.path.endswith(suffix))
    return store.file_path(home, entry, name)


@functools.lru_cache(maxsize=2)
def _entities(root: str, key: str) -> EntityExtractor:
    home = TctHome(Path(root))
    entry = _entry(key, "gliner2-boundary")
    _ready(home, entry)
    return EntityExtractor(
        _tokenizer(_file(home, entry, "tokenizer.json")),
        _session(_file(home, entry, "encoder_int4.onnx")),
        _session(_file(home, entry, "boundary.onnx")),
        entry,
    )


@functools.lru_cache(maxsize=2)
def _classifier(root: str, key: str) -> Classifier:
    home = TctHome(Path(root))
    entry = _entry(key, "gliner2-decide")
    _ready(home, entry)
    return Classifier(
        _tokenizer(_file(home, entry, "tokenizer.json")),
        _session(_file(home, entry, "model_q8b.onnx")),
        entry,
    )


def entity_extractor(home: TctHome, key: str = "gliner25-multi-int4") -> EntityExtractor:
    """The entity and PII extractor of ``key``, loaded once (two models are kept at most).
    Raise ``model_unavailable`` when the extra or the weights are missing."""
    return _entities(str(home.root), key)


def classifier(home: TctHome, key: str = "gliner25-decide-q8") -> Classifier:
    """The zero-shot classifier of ``key`` (see ``entity_extractor``)."""
    return _classifier(str(home.root), key)
