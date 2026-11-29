"""Torch-free inference for GLiNER2.5 (boundary architecture) and GLiClass ONNX exports.

The prompt layout, word splitter, abstention rule and "flat" overlap policy are ports of the
`gliner2` 2.2.0 package (Apache-2.0): processor.py, processing/word_splitter.py,
inference/overlap.py, models/boundary/engine.py.
"""

from __future__ import annotations

import bisect
import re
import sys
import unicodedata
from functools import lru_cache

import numpy as np

from common import Files, session

SPECIAL = [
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
]
_MARKS = "".join(
    chr(c) for c in range(sys.maxunicode + 1) if unicodedata.category(chr(c)).startswith("M")
)
_WORD = rf"[\w{_MARKS}‌‍]"
WORDS = re.compile(
    rf"""(?:https?://[^\s]+|www\.[^\s]+)
    |[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{{2,}}
    |@[a-z0-9_]+
    |{_WORD}+(?:[-_]{_WORD}+)*
    |\S""",
    re.VERBOSE | re.IGNORECASE,
)


def split_words(text: str) -> list[tuple[str, int, int]]:
    return [(m.group().lower(), m.start(), m.end()) for m in WORDS.finditer(text)]


class Gliner2:
    def __init__(self, key: str) -> None:
        self.files = Files(key)
        self.tok = self.files.tokenizer()
        self.ids = lru_cache(maxsize=100_000)(
            lambda token: tuple(self.tok.encode(token, add_special_tokens=False).ids)
        )
        for name in SPECIAL:
            assert len(self.ids(name)) == 1, f"special token {name} is not in the tokenizer"
        names = [e["path"] for e in self.files.model["files"]]
        self.single = any(n.endswith("model_q8b.onnx") for n in names)
        if self.single:  # classification-only export: ids + marker positions -> logits
            self.model = session(self.files("model_q8b.onnx"))
        else:
            encoder = next(n for n in names if "encoder" in n)
            self.encoder = session(self.files(encoder))
            self.boundary = session(self.files("boundary.onnx"))
            self.classifier = session(self.files("classifier.onnx"))

    def _schema(self, task: str, labels: list[str], marker: str) -> tuple[list[int], list[int]]:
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
        assert len(marks) == len(labels)
        return ids, marks

    @staticmethod
    def _normalise(text: str) -> str:
        if not text:
            return "."
        return text if text.endswith((".", "!", "?")) else text + "."

    def classify(
        self, text: str, task: str, labels: list[str], descriptions: list[str] | None, budget: int
    ) -> list[float]:
        """Logits per label; the document is cut to `budget` sub-tokens."""
        prompt = task
        if descriptions:
            prompt += "".join(
                f" [DESCRIPTION] {label}: {desc}" for label, desc in zip(labels, descriptions)
            )
        ids, marks = self._schema(prompt, labels, "[L]")
        used = 0
        for word, _, _ in split_words(self._normalise(text[: budget * 12])):
            sub = self.ids(word)
            if used + len(sub) > budget:
                break
            ids.extend(sub)
            used += len(sub)
        input_ids = np.array([ids], dtype=np.int64)
        mask = np.ones_like(input_ids)
        if self.single:
            positions = np.array([marks], dtype=np.int64)
            out = self.model.run(
                None,
                {"input_ids": input_ids, "attention_mask": mask, "marker_positions": positions},
            )[0]
            return [float(v) for v in out[0]]
        hidden = self.encoder.run(None, {"input_ids": input_ids, "attention_mask": mask})[0][0]
        out = self.classifier.run(None, {"hidden_state": hidden[marks].astype(np.float32)})[0]
        return [float(v) for v in out[:, 0]]

    def windows(self, text: str, budget: int, overlap: int = 15):
        """Cut a document into windows of at most `budget` sub-tokens, overlapping by words."""
        words = split_words(text)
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

    def entities(
        self,
        text: str,
        labels: list[str],
        budget: int,
        floor: float = 0.2,
        max_windows: int = 12,
    ) -> list[list]:
        """Candidates [label index, score, window, first word, end word, surface] >= floor."""
        text = self._normalise(text)
        prefix, marks = self._schema("entities", labels, "[E]")
        found = []
        for number, words in enumerate(self.windows(text, budget)):
            if number >= max_windows:
                break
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
            scores = 1 / (1 + np.exp(-logits[0]))
            for q in range(len(labels)):
                if 1 / (1 + np.exp(-null[0][q])) > 0.5:  # the model abstains for this label
                    continue
                for c in np.nonzero(valid[0][q] & (scores[q] >= floor))[0]:
                    a, b = int(index[0][q][c][0]), int(index[0][q][c][1])
                    if 0 <= a < b <= len(words):
                        surface = text[words[a][1] : words[b - 1][2]].strip()
                        found.append([q, round(float(scores[q][c]), 4), number, a, b, surface])
        return found


def flat_spans(items: list[tuple[float, int, int, str]]) -> list[tuple[float, int, int, str]]:
    """Maximum total score set of non-overlapping [start, end) spans (one label, one window)."""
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


class GliClass:
    def __init__(self, key: str) -> None:
        self.files = Files(key)
        self.tok = self.files.tokenizer()
        name = self.files.model["files"][0]["path"]
        self.model = session(self.files(name))
        assert self.tok.token_to_id("<<LABEL>>") is not None

    def classify(
        self, text: str, task: str, labels: list[str], descriptions: list[str] | None, budget: int
    ) -> list[float]:
        if descriptions:
            labels = [f"{label}: {desc}" for label, desc in zip(labels, descriptions)]
        head = "".join(f"<<LABEL>>{label}" for label in labels) + "<<SEP>>"
        body = self.tok.encode(text[: budget * 12], add_special_tokens=False).ids[:budget]
        prefix = self.tok.encode(head, add_special_tokens=False).ids
        cls, sep = self.tok.encode("", add_special_tokens=True).ids
        input_ids = np.array([[cls, *prefix, *body, sep]], dtype=np.int64)
        out = self.model.run(
            ["logits"], {"input_ids": input_ids, "attention_mask": np.ones_like(input_ids)}
        )[0]
        return [float(v) for v in out[0][: len(labels)]]


def load_classifier(key: str):
    return GliClass(key) if key.startswith("gliclass") else Gliner2(key)
