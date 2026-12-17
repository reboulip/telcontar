"""The placement engine, stages 1 and 2: the rules of the taxonomy, then the neighbours that
already have a category. Pure functions: no base, no files.

A document no stage is sure about stays ``decided=False`` with its best guess; a later stage (the
local classifier, the model, then the user) takes it from there.
"""

from __future__ import annotations

import fnmatch
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from posixpath import basename, dirname, splitext
from types import MappingProxyType

from rapidfuzz import fuzz

from telcontar.core.calibration import DECIDE
from telcontar.core.safety.collisions import collision_key
from telcontar.core.taxonomy import Category, Match, Taxonomy

RULE_CONFIDENCE = 0.95
PROPOSED_RULE_CONFIDENCE = 0.7
"""A rule of a category no person validated yet."""
SIMILAR = 70
TOP = 5
RULES_PRODUCER = "tct-placement/rules@1"
NEIGHBOURS_PRODUCER = "tct-placement/neighbours@1"


@dataclass(frozen=True)
class Doc:
    doc_id: str
    path: str
    content_id: str
    type: str = ""


@dataclass(frozen=True)
class Proposal:
    doc_id: str
    category: str | None = None
    confidence: float = 0.0
    stage: str | None = None
    producer: str = ""
    candidates: list[tuple[str, float]] = field(default_factory=list)
    floor: float = DECIDE
    """The threshold of the stage that made it."""

    @property
    def decided(self) -> bool:
        return self.category is not None and self.confidence >= self.floor


def _any(value: str, patterns: Sequence[str]) -> bool:
    return any(fnmatch.fnmatchcase(value.casefold(), p.casefold()) for p in patterns)


def _contained(patterns: Sequence[str]) -> list[str]:
    """A name pattern without a wildcard is a word the name contains (gate G4: ``paie``)."""
    return [p if any(c in p for c in "*?[") else f"*{p}*" for p in patterns]


def _rule(doc: Doc, rule: Match) -> bool:
    """AND across the keys of the rule, OR within one. An empty rule matches nothing."""
    if not (rule.folders or rule.names or rule.extensions or rule.types):
        return False
    extension = splitext(doc.path)[1].lstrip(".")
    return (
        (not rule.folders or _any(dirname(doc.path), rule.folders))
        and (not rule.names or _any(basename(doc.path), _contained(rule.names)))
        and (not rule.extensions or _any(extension, [e.lstrip(".") for e in rule.extensions]))
        and (not rule.types or _any(doc.type, rule.types))
    )


def _target(doc: Doc, category: Category) -> str | None:
    """The category a document goes to by this category's rules: itself, the one an exception
    names, or none (no rule matches, or an exception keeps it undecided)."""
    if not any(_rule(doc, rule) for rule in category.rules):
        return None
    for exception in category.unless:
        if exception.match is not None and _rule(doc, exception.match):
            return exception.to
    return category.id


def match_rules(doc: Doc, taxonomy: Taxonomy) -> Proposal | None:
    """The deepest category whose rule matches. Matches in two branches stay undecided."""
    by_id = {c.id: c for c in taxonomy.categories}

    def chain(category_id: str) -> list[str]:
        parent = by_id[category_id].parent
        return [category_id, *(chain(parent) if parent else [])]

    found = list(dict.fromkeys(t for c in taxonomy.categories if (t := _target(doc, c))))
    if not found:
        return None
    best = max(found, key=lambda cid: len(chain(cid)))
    confidence = RULE_CONFIDENCE if by_id[best].status == "validated" else PROPOSED_RULE_CONFIDENCE
    if set(found) - set(chain(best)):
        shared = [(cid, round(confidence / len(found), 3)) for cid in found]
        return Proposal(doc.doc_id, best, shared[0][1], "rules", RULES_PRODUCER, shared)
    return Proposal(doc.doc_id, best, confidence, "rules", RULES_PRODUCER, [(best, confidence)])


def _words(path: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", splitext(basename(path))[0].casefold()))


class Neighbours:
    """The documents that have a category, and what they say about the others."""

    def __init__(
        self,
        docs: Sequence[Doc],
        seeds: Mapping[str, str],
        voters: Mapping[str, str] | None = None,
    ) -> None:
        """``seeds`` compare by content and name; only ``voters`` (default: all of them) speak for
        their folder, so a name rule does not take the rest of an inbox with it."""
        self.by_content: dict[str, set[str]] = defaultdict(set)
        self.names: list[tuple[str, str]] = []
        self.folders: dict[str, Counter[str]] = defaultdict(Counter)
        self.sizes = Counter(collision_key(dirname(d.path)) for d in docs)
        for doc in docs:
            if (category := seeds.get(doc.doc_id)) is None:
                continue
            self.by_content[doc.content_id].add(category)
            self.names.append((_words(doc.path), category))
            if voters is None or doc.doc_id in voters:
                self.folders[collision_key(dirname(doc.path))][category] += 1

    def _by_name(self, doc: Doc) -> tuple[str, float] | None:
        words = _words(doc.path)
        if not words:
            return None
        # shortcut: compares with every placed document; index the names if a base gets too big
        scored = [(fuzz.token_sort_ratio(words, other), category) for other, category in self.names]
        top = sorted((s for s in scored if s[0] >= SIMILAR), reverse=True)[:TOP]
        if not top:
            return None
        votes: defaultdict[str, float] = defaultdict(float)
        for score, category in top:
            votes[category] += score
        category = max(votes, key=lambda c: votes[c])
        nearest = max(score for score, other in top if other == category)
        return category, round(0.95 * (votes[category] / sum(votes.values())) * nearest / 100, 3)

    def _by_folder(self, doc: Doc) -> tuple[str, float] | None:
        folder = collision_key(dirname(doc.path))
        votes = self.folders.get(folder)
        if not folder or not votes or votes.total() < 3:
            return None
        category, count = votes.most_common(1)[0]
        share = count / votes.total()
        if share < 0.8:
            return None
        # A few placed files say little about a mixed folder: full weight once half of it agrees.
        covered = votes.total() / self.sizes[folder] >= 0.5
        return category, round(share * (0.95 if covered else 0.55), 3)

    def propose(self, doc: Doc) -> Proposal | None:
        same = self.by_content.get(doc.content_id)
        if same and len(same) == 1:
            (category,) = same
            return Proposal(
                doc.doc_id, category, 0.97, "neighbours", NEIGHBOURS_PRODUCER, [(category, 0.97)]
            )
        guesses = [g for g in (self._by_name(doc), self._by_folder(doc)) if g is not None]
        if not guesses:
            return None
        guesses.sort(key=lambda g: g[1], reverse=True)
        category, confidence = guesses[0]
        if len(guesses) == 2 and guesses[1][0] != category:
            confidence = round(max(confidence - 0.3, 0.0), 3)
        return Proposal(
            doc.doc_id, category, confidence, "neighbours", NEIGHBOURS_PRODUCER, guesses
        )


def place(
    docs: Sequence[Doc],
    taxonomy: Taxonomy,
    seeds: Mapping[str, str],
    floors: Mapping[str, float] = MappingProxyType({}),
) -> list[Proposal]:
    """Stage 1 then stage 2 for the documents with no seed, in the given order. ``seeds`` are the
    confirmed placements; the examples of the taxonomy and the rule matches join them."""
    known = {c.id for c in taxonomy.categories}

    def held_to(proposal: Proposal | None) -> Proposal | None:
        if proposal is None or proposal.stage is None:
            return proposal
        return replace(proposal, floor=floors.get(proposal.stage, DECIDE))

    ruled = {d.doc_id: held_to(match_rules(d, taxonomy)) for d in docs if d.doc_id not in seeds}
    examples = {e.upper(): c.id for c in taxonomy.categories for e in c.examples}
    confirmed = examples | {i: c for i, c in seeds.items() if c in known}
    ruling_seeds = {i: p.category for i, p in ruled.items() if p and p.category and p.decided}
    neighbours = Neighbours(docs, examples | ruling_seeds | confirmed, voters=confirmed)
    out = []
    for doc in docs:
        if doc.doc_id in seeds:
            continue
        ruling = ruled[doc.doc_id]
        if ruling is not None and ruling.decided:
            out.append(ruling)
            continue
        guess = held_to(neighbours.propose(doc))
        if guess is None or (
            not guess.decided and ruling is not None and ruling.confidence >= guess.confidence
        ):
            guess = ruling
        out.append(guess or Proposal(doc.doc_id))
    return out
