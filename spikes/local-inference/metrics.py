"""Metrics: macro-F1, set micro-F1, calibration, ranking, bootstrap intervals."""

from __future__ import annotations

from collections import Counter

import numpy as np


def macro_f1(pairs: list[tuple[str, str]]) -> float:
    """pairs = (gold, predicted); mean F1 over the classes present in the gold labels."""
    gold = Counter(g for g, _ in pairs)
    predicted = Counter(p for _, p in pairs)
    hit = Counter(g for g, p in pairs if g == p)
    return float(np.mean([2 * hit[c] / (gold[c] + predicted[c]) for c in gold])) if gold else 0.0


def accuracy(pairs: list[tuple[str, str]]) -> float:
    return sum(g == p for g, p in pairs) / len(pairs) if pairs else 0.0


def bootstrap(items: list, statistic, rounds: int = 500, seed: int = 7) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    values = [
        statistic([items[i] for i in rng.integers(0, len(items), len(items))])
        for _ in range(rounds)
    ]
    return float(np.percentile(values, 2.5)), float(np.percentile(values, 97.5))


def softmax(logits: np.ndarray, temperature: float = 1.0) -> np.ndarray:
    z = logits / temperature
    z = z - z.max(axis=-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)


def ece(confidence: np.ndarray, correct: np.ndarray, bins: int = 10) -> float:
    edges = np.minimum((confidence * bins).astype(int), bins - 1)
    total = 0.0
    for b in range(bins):
        mask = edges == b
        if mask.any():
            total += mask.mean() * abs(correct[mask].mean() - confidence[mask].mean())
    return float(total)


def fit_temperature(logits: np.ndarray, gold: np.ndarray) -> float:
    """Temperature minimising the negative log-likelihood (grid on a log scale)."""
    grid = np.exp(np.linspace(np.log(0.05), np.log(20), 400))
    rows = np.arange(len(gold))
    losses = [-np.log(softmax(logits, t)[rows, gold] + 1e-12).mean() for t in grid]
    return float(grid[int(np.argmin(losses))])


def prf(true_positive: int, predicted: int, gold: int) -> dict:
    precision = true_positive / predicted if predicted else 0.0
    recall = true_positive / gold if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "gold": gold,
        "predicted": predicted,
    }


def ranking(scores: np.ndarray, positives: dict[int, set[int]], k: int = 10) -> list[dict]:
    """Per query: recall@k and average precision of its partners among all other documents."""
    out = []
    for q, wanted in positives.items():
        row = scores[q].astype(float).copy()
        row[q] = -np.inf
        order = np.argsort(-row, kind="stable")[: len(row) - 1]
        ranks = [i + 1 for i, d in enumerate(order) if int(d) in wanted]
        out.append(
            {
                "recall": sum(r <= k for r in ranks) / len(wanted),
                "ap": sum((n + 1) / r for n, r in enumerate(ranks)) / len(wanted),
            }
        )
    return out
