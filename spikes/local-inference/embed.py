"""Embedding and reranker runners, plus the lexical baselines for near-duplicate pre-sorting."""

from __future__ import annotations

import zlib

import numpy as np
from rapidfuzz import fuzz

from common import Files, session

PROMPTS = {
    "embeddinggemma-q8": "title: none | text: ",
    "e5-small-int8": "query: ",
}
POOLING = {
    "embeddinggemma-q8": "model",  # the graph returns sentence_embedding
    "qwen3-embed-int8": "last",
    "e5-small-int8": "mean",
    "granite-97m-uint8": "cls",
}


class Embedder:
    def __init__(self, key: str) -> None:
        self.key = key
        self.files = Files(key)
        self.tok = self.files.tokenizer()
        self.model = session(self.files(".onnx"))
        self.inputs = {i.name: i.shape for i in self.model.get_inputs()}

    def __call__(self, text: str, budget: int) -> np.ndarray:
        text = PROMPTS.get(self.key, "") + text[: budget * 12]
        ids = self.tok.encode(text, add_special_tokens=True).ids
        if len(ids) > budget:  # keep the closing special token
            ids = [*ids[: budget - 1], ids[-1]]
        if self.key == "qwen3-embed-int8":
            eos = self.tok.token_to_id("<|endoftext|>")
            if ids[-1] != eos:
                ids.append(eos)
        input_ids = np.array([ids], dtype=np.int64)
        feed = {"input_ids": input_ids, "attention_mask": np.ones_like(input_ids)}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(input_ids)
        if "position_ids" in self.inputs:
            feed["position_ids"] = np.arange(len(ids), dtype=np.int64)[None]
        for name, shape in self.inputs.items():
            if name.startswith("past_key_values"):
                feed[name] = np.zeros((1, shape[1], 0, shape[3]), dtype=np.float32)
        pooling = POOLING[self.key]
        if pooling == "model":
            vector = self.model.run(["sentence_embedding"], feed)[0][0]
        else:
            hidden = self.model.run(["last_hidden_state"], feed)[0][0]
            vector = {"last": hidden[-1], "cls": hidden[0], "mean": hidden.mean(0)}[pooling]
        vector = vector.astype(np.float32)
        return vector / (np.linalg.norm(vector) or 1.0)


class Reranker:
    def __init__(self, key: str) -> None:
        self.files = Files(key)
        self.tok = self.files.tokenizer()
        self.model = session(self.files(".onnx"))

    def __call__(self, left: str, right: str, budget: int) -> float:
        half = (budget - 4) // 2
        a = self.tok.encode(left[: half * 12], add_special_tokens=False).ids[:half]
        b = self.tok.encode(right[: half * 12], add_special_tokens=False).ids[:half]
        start, end = self.tok.encode("", add_special_tokens=True).ids
        ids = np.array([[start, *a, end, end, *b, end]], dtype=np.int64)  # XLM-R pair layout
        logits = self.model.run(
            ["logits"], {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        )[0]
        return float(logits[0][0])


def minhash(text: str, permutations: int = 128, shingle: int = 5) -> np.ndarray:
    words = text.lower().split()
    grams = {" ".join(words[i : i + shingle]) for i in range(max(1, len(words) - shingle + 1))}
    hashes = np.array([zlib.crc32(g.encode()) for g in grams], dtype=np.uint64)
    rng = np.random.default_rng(42)
    prime = np.uint64(4294967311)
    a = rng.integers(1, 2**31, permutations, dtype=np.uint64)
    b = rng.integers(0, 2**31, permutations, dtype=np.uint64)
    return ((np.outer(a, hashes) + b[:, None]) % prime).min(axis=1)


def baseline_scores(texts: list[str]) -> dict[str, np.ndarray]:
    signatures = np.stack([minhash(t) for t in texts])
    jaccard = np.stack([(signatures == row).mean(axis=1) for row in signatures])
    heads = [t[:3000] for t in texts]
    fuzzy = np.zeros((len(texts), len(texts)))
    for i, left in enumerate(heads):
        for j in range(i + 1, len(heads)):
            fuzzy[i, j] = fuzzy[j, i] = fuzz.token_sort_ratio(left, heads[j]) / 100
    return {"minhash5": jaccard, "rapidfuzz": fuzzy}
