"""Entity resolution: which known people or organisations a name may be.

Candidates only. A candidate is a question for the model, then for the user; nothing here merges.
A bare surname matches every person with it (token-set ratio): that is why a merge below
confidence 0.8 asks a person.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from rapidfuzz import fuzz

from telcontar.core.graph.fold import fold

CUTOFF = 85
LIMIT = 5
_HONORIFICS = {"m", "mr", "mrs", "ms", "mme", "mlle", "dr", "frau", "herr"}


@dataclass(frozen=True)
class Candidate:
    id: str
    name: str
    score: int
    rule: str  # token_set | initials | honorific


def _tokens(name: str) -> list[str]:
    return fold(name.replace(".", " ").replace(",", " ")).split()


def _bare(tokens: list[str]) -> list[str]:
    return [t for t in tokens if t not in _HONORIFICS]


def _initials(a: list[str], b: list[str]) -> bool:
    """``j dupont`` ~ ``jean dupont``: same last token, the others agree on their first letter and
    at least one of each pair is a single letter."""
    if len(a) != len(b) or len(a) < 2 or a[-1] != b[-1]:
        return False
    return all(x[0] == y[0] and (len(x) == 1 or len(y) == 1) for x, y in zip(a[:-1], b[:-1]))


def _score(query: list[str], other: str) -> tuple[int, str] | None:
    names = _tokens(other)
    if not query or not names:
        return None
    bare_q, bare_o = _bare(query), _bare(names)
    if query != bare_q or names != bare_o:
        if bare_q == bare_o and bare_q:
            return 100, "honorific"
    if _initials(bare_q, bare_o):
        return 90, "initials"
    score = round(fuzz.token_set_ratio(" ".join(bare_q), " ".join(bare_o)))
    return (score, "token_set") if score >= CUTOFF else None


def candidates(name: str, pool: Iterable[tuple[str, str, list[str]]]) -> list[Candidate]:
    """The best known entities for ``name``. ``pool`` is ``(id, name, aliases)`` of the live roots
    of the same kind. The best of a root's names counts."""
    query = _tokens(name)
    found: list[Candidate] = []
    for entity_id, known, aliases in pool:
        scored = [(s, known) for n in (known, *aliases) if (s := _score(query, n)) is not None]
        if scored:
            best = max(scored, key=lambda item: item[0][0])
            found.append(Candidate(entity_id, known, best[0][0], best[0][1]))
    found.sort(key=lambda c: (-c.score, c.name, c.id))
    return found[:LIMIT]
