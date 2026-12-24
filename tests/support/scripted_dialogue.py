"""A model-free asker for the dialogue journey, and the scorer of the question set.

It follows the steps of the ``tct-dialogue`` skill with plain code: the words of the question go to
``search`` (mode any), the candidate units are read back with ``graph_query`` (so their validity
comes from the graph), and the unit it picks is traced to its fragment with a second ``graph_query``.
The pick is by word overlap (5-character stems, weighted by how rare a stem is among the candidates).
It never sees the ground truth. What it measures is retrieval and citation, not the quality of a
model's answer: a real model reads the passage and may do better or worse (documented limit).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from telcontar.core.client import InProcessClient
from tests.support.graph_truth import Truth

ASKER = "mcp:asker"
STOP = frozenset(
    "le la les un une des de du d l et ou en au aux a à est sont ce cet cette ces quel quelle quels "
    "quelles qui que quoi dont où comment combien quand pourquoi pour par sur sous dans avec sans "
    "il elle ils elles on nous vous se sa son ses leur leurs ne pas plus the of to in is are what "
    "which who how many when why does do".split()
)
UNITS = (
    "MATCH (k:KnowledgeUnit) WHERE k.id IN $ids RETURN k.id, k.name, k.validity, k.date LIMIT 100"
)
SOURCE = "MATCH (k:KnowledgeUnit)-[:EXTRACTED_FROM]->(f:Fragment) WHERE k.id IN $ids RETURN k.id, f.id LIMIT 50"


def fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in plain if not unicodedata.combining(c))


def words(text: str) -> list[str]:
    found = re.findall(r"[a-z0-9]+", fold(text))
    return [w for w in found if w not in STOP and len(w) > 2]


def stems(text: str) -> list[str]:
    return [w[:5] for w in words(text)]


@dataclass
class Answer:
    question: str
    unit: str | None = None
    fragment: str | None = None
    statement: str | None = None
    calls: list[str] = field(default_factory=list)


async def _call(
    client: InProcessClient, answer: Answer, method: str, kb: str, **params: Any
) -> Any:
    answer.calls.append(method)
    return await client.engine.call(method, {"kb": kb, **params}, actor=ASKER)


async def ask(client: InProcessClient, kb: str, question: str) -> Answer:
    answer = Answer(question)
    wanted = stems(question)
    if not wanted:
        return answer
    found = await _call(
        client, answer, "kb.search", kb, query=" ".join(words(question)), mode="any", limit=100
    )
    ids = [h["node_id"] for h in found["hits"] if h["kind"] == "ku"]
    if not ids:
        return answer
    rows = (await _call(client, answer, "graph.query", kb, cypher=UNITS, params={"ids": ids}))[
        "rows"
    ]
    current = [
        (r[0], str(r[1])) for r in rows if r[2] == "in_force"
    ]  # replaced and clashing: history
    if not current:
        return answer
    document_frequency = Counter(s for _, text in current for s in set(stems(text)))
    total = len(current)

    def score(text: str) -> float:
        shared = set(stems(text)) & set(wanted)
        return sum(math.log(1 + total / document_frequency[s]) for s in shared)

    rank = {unit: place for place, unit in enumerate(ids)}  # the BM25 order breaks ties
    best = max(current, key=lambda c: (score(c[1]), -rank[c[0]]))
    answer.unit, answer.statement = best
    cited = (
        await _call(client, answer, "graph.query", kb, cypher=SOURCE, params={"ids": [best[0]]})
    )["rows"]
    answer.fragment = str(cited[0][1]) if cited else None
    return answer


@dataclass
class Score:
    total: int
    correct: int
    source_match: int
    superseded: int
    misses: list[str]
    unsourced: int = 0


def score(truth: Truth, answers: list[Answer]) -> Score:
    """Count, never average: the figures are whole questions."""
    questions = truth.gt["questions"]
    older_docs = {
        truth.doc_id(rel["to"])
        for rel in truth.gt["relations"]
        if rel["kind"] == "supersedes" and rel["to"] in truth.docs
    }
    result = Score(len(questions), 0, 0, 0, [])
    for number, (question, answer) in enumerate(zip(questions, answers, strict=True), start=1):
        expected_unit = truth.kus[f"ku:q{number}:new"]
        expected_source = truth.fragment(question["sources"][0])
        replaced = {truth.fragment(s) for s in question["superseded_sources"]}
        if "graph.query" not in answer.calls:
            result.unsourced += 1  # an answer that did not come from the graph does not count
        right = answer.unit == expected_unit and "graph.query" in answer.calls
        cited = answer.fragment == expected_source
        result.correct += right
        result.source_match += cited
        stale = answer.fragment in replaced or (
            answer.fragment is not None
            and any(answer.fragment.startswith(truth.docs[p]["content_id"]) and truth.doc_id(p) in older_docs
                    for p in truth.docs)
        )  # fmt: skip
        result.superseded += bool(stale)
        if not (right and cited):
            result.misses.append(f"q{number}: {question['q']} -> {answer.statement!r}")
    return result
