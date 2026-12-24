"""Which documents may belong together: exact copies, near copies, name families, communities of
the graph, and pairs of units that could clash. No model, and the same answer every time.

``numpy`` and ``networkx`` load inside the functions that need them: the MCP server imports the
command modules at start.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from posixpath import dirname, splitext
from typing import Any

from rapidfuzz import fuzz

from telcontar.core.graph.current import ku_state
from telcontar.core.graph.fold import fold
from telcontar.core.graph.lifecycle import root_id
from telcontar.core.repository.store import RecordStore

PERMUTATIONS, BANDS = 128, 32  # 32 bands of 4 rows
NEAR = 0.5  # estimated Jaccard of the word 5-grams from which two texts are near copies
SAME_NAME = 90.0  # RapidFuzz token_sort_ratio, same folder and extension only
FAMILY_LIMIT = 12  # a longer family is a series (dated minutes), not versions of one document
GROUP_DOCS, GROUP_PAIRS = 30, 100
COMMUNITY_DOCS = 12
CONCEPT_PAIRS = 50
BUCKET_LIMIT = 50
_PRIME = 4_294_967_311  # the first prime above 2**32

_WORD = re.compile(r"\w+")
_SLIDE = re.compile(r"^<!-- Slide number: \d+ -->$", re.M)
_DATE = re.compile(
    r"(?<!\d)(?:(?:19|20)\d\d[-_. ]?[01]\d[-_. ]?[0-3]\d|[0-3]\d[-_. ][01]\d[-_. ](?:19|20)\d\d)"
    r"(?!\d)"
)
_VERSION = re.compile(
    r"(?<![a-z0-9])(?:v(?:ersion)?[ ._]?\d+(?:[._]\d+)*|final\d*|def(?:initive?|initif)?|draft|"
    r"brouillon|ebauche|entwurf)(?![a-z0-9])"
)
_COPY = re.compile(r"(?<![a-z0-9])(?:copie de|copy of|kopie von|copie|copy|kopie)(?![a-z0-9])")
_NUMBERED = re.compile(r"\(\d+\)")


@dataclass(frozen=True)
class Doc:
    doc_id: str
    path: str
    content_id: str
    title: str = ""
    date: str = ""


@dataclass
class Pair:
    a: str
    b: str
    exact: bool = False
    jaccard: float | None = None
    name: float | None = None
    shared_fragments: int = 0
    community: bool = False
    kus: list[tuple[str, str]] = field(default_factory=list)

    @property
    def near(self) -> bool:
        return self.jaccard is not None and self.jaccard >= NEAR

    @property
    def strong(self) -> bool:
        """A link between the two files themselves, not between what they speak of."""
        return self.exact or self.near or self.name is not None

    @property
    def score(self) -> float:
        return max(
            1.0 if self.exact else 0.0,
            (self.jaccard or 0.0) if self.near else 0.0,
            0.4 + 0.5 * (self.jaccard or 0.0) if self.name is not None else 0.0,
            0.5 if self.kus else 0.0,
            0.3 if self.community else 0.0,
        )

    @property
    def signals(self) -> list[str]:
        found = {
            "exact": self.exact,
            "near": self.near,
            "name": self.name is not None,
            "community": self.community,
            "ku_pairs": bool(self.kus),
        }
        return [signal for signal, there in found.items() if there]


@dataclass
class Group:
    docs: list[str]
    pairs: list[Pair]

    @property
    def score(self) -> float:
        return max((p.score for p in self.pairs), default=0.0)

    @property
    def signals(self) -> list[str]:
        return sorted({signal for p in self.pairs for signal in p.signals})


def _stem(path: str) -> str:
    return fold(splitext(path.rsplit("/", 1)[-1])[0]).replace("_", " ")


def version_hint(path: str) -> str:
    """The version or date a file name carries (``""``: none)."""
    stem = _stem(path)
    found = _VERSION.search(stem) or _DATE.search(stem)
    return found.group().strip() if found else ""


def family_key(path: str) -> str:
    """The file name without what tells versions and copies apart."""
    stem = _stem(path)
    for pattern in (_DATE, _VERSION, _COPY, _NUMBERED):
        stem = pattern.sub(" ", stem)
    return " ".join(_WORD.findall(stem))


def shingles(text: str) -> set[str]:
    words = _WORD.findall(fold(_SLIDE.sub(" ", text)))
    if len(words) <= 5:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + 5]) for i in range(len(words) - 4)}


def signature(text: str) -> Any:
    """The MinHash of a text (``None``: no words). Seeded, so it is the same on every machine."""
    import numpy as np

    found = shingles(text)
    if not found:
        return None
    values = np.fromiter(
        (
            int.from_bytes(hashlib.blake2b(s.encode("utf-8"), digest_size=4).digest(), "big")
            for s in found
        ),
        dtype=np.uint64,
        count=len(found),
    )
    seeds = np.random.default_rng(0).integers(1, 2**31, size=(2, PERMUTATIONS), dtype=np.uint64)
    return np.array(
        [((a * values + b) % _PRIME).min() for a, b in zip(seeds[0], seeds[1], strict=True)]
    )


def estimate(a: Any, b: Any) -> float:
    """The estimated Jaccard of two signatures."""
    return round(float((a == b).mean()), 3)


def near_pairs(signatures: Mapping[str, Any], warnings: list[str]) -> dict[tuple[str, str], float]:
    """The pairs of keys whose texts are near copies, with their estimated Jaccard."""
    buckets: dict[tuple[int, bytes], list[str]] = defaultdict(list)
    rows = PERMUTATIONS // BANDS
    for key in sorted(signatures):
        for band in range(BANDS):
            buckets[(band, signatures[key][band * rows : (band + 1) * rows].tobytes())].append(key)
    candidates: set[tuple[str, str]] = set()
    cut = False
    for members in buckets.values():
        cut = cut or len(members) > BUCKET_LIMIT
        candidates.update(combinations(members[:BUCKET_LIMIT], 2))
    if cut:
        warnings.append(
            f"more than {BUCKET_LIMIT} texts look alike in places: only the first were compared"
        )
    out = {}
    for a, b in candidates:
        if (found := estimate(signatures[a], signatures[b])) >= NEAR:
            out[(a, b)] = found
    return out


def name_pairs(docs: Sequence[Doc]) -> dict[tuple[str, str], float]:
    """Documents whose names say they are versions or copies of one another."""
    families: dict[str, list[Doc]] = defaultdict(list)
    folders: dict[tuple[str, str], list[Doc]] = defaultdict(list)
    for doc in docs:
        if key := family_key(doc.path):
            families[key].append(doc)
        folders[(dirname(doc.path), splitext(doc.path)[1].casefold())].append(doc)
    out: dict[tuple[str, str], float] = {}
    for members in families.values():
        if len(members) <= FAMILY_LIMIT:
            for a, b in combinations(members, 2):
                out[_key(a.doc_id, b.doc_id)] = 100.0
    for members in folders.values():
        # shortcut: all pairs of one folder, quadratic; block by the first word if a folder of
        # thousands of files of one type makes the job slow
        for a, b in combinations(members, 2):
            left, right = _stem(a.path), _stem(b.path)
            # names that differ by a number only are a series (invoice 1, invoice 2), not copies
            if re.sub(r"\d+", "", left) == re.sub(r"\d+", "", right) and left != right:
                continue
            ratio = fuzz.token_sort_ratio(left, right, score_cutoff=SAME_NAME)
            if ratio:
                out.setdefault(_key(a.doc_id, b.doc_id), round(ratio, 1))
    return out


def _key(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def graph_edges(records: RecordStore, docs: Sequence[Doc]) -> set[tuple[str, str]]:
    """``(doc_id, node_id)`` for each concept or entity a document speaks of."""
    by_content: dict[str, list[str]] = defaultdict(list)
    ids = set()
    for doc in docs:
        by_content[doc.content_id].append(doc.doc_id)
        ids.add(doc.doc_id)
    edges: set[tuple[str, str]] = set()
    for _, data in records.live("ku"):
        if data.get("status") == "rejected":
            continue
        for concept in data.get("about") or []:
            node = root_id(records, "concept", concept)
            edges.update((doc_id, node) for doc_id in by_content.get(_content_of(data), []))
    for _, data in records.live("relation"):
        if data.get("status") == "rejected":
            continue
        ends = (str(data.get("from")), str(data.get("to")))
        for doc_id, other in (ends, ends[::-1]):
            if doc_id not in ids or other in ids:
                continue
            for kind in ("concept", "entity"):
                if records.get(kind, other) is not None:
                    edges.add((doc_id, root_id(records, kind, other)))
    return edges


def _content_of(unit: Mapping[str, Any]) -> str:
    return str((unit.get("provenance") or {}).get("fragment") or "").split("#")[0]


def communities(edges: Iterable[tuple[str, str]]) -> list[list[str]]:
    """The documents of each community of the document-to-node graph, from 2 to 12."""
    import networkx as nx

    graph = nx.Graph()
    documents = set()
    for doc_id, node in sorted(edges):
        graph.add_edge(doc_id, f"node:{node}")
        documents.add(doc_id)
    if not documents:
        return []
    found = nx.community.louvain_communities(graph, seed=0)
    members = (sorted(documents & community) for community in found)
    return sorted(m for m in members if 2 <= len(m) <= COMMUNITY_DOCS)


def ku_pairs(
    records: RecordStore, docs: Sequence[Doc], warnings: list[str]
) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """Pairs of units in force, of one type, about one concept, from two different texts, that no
    contradiction or replacement links yet: what a reader should compare. By document pair."""
    first: dict[str, str] = {}
    for doc in sorted(docs, key=lambda d: d.path):
        first.setdefault(doc.content_id, doc.doc_id)
    known = {frozenset(data.get("kus") or []) for _, data in records.live("contradiction")}
    units: dict[tuple[str, str], list[tuple[str, str, str]]] = defaultdict(list)
    replaced: set[frozenset[str]] = set()
    for ku_id, data in records.live("ku"):
        if data.get("replaces"):
            replaced.add(frozenset((ku_id, str(data["replaces"]))))
        content = _content_of(data)
        if data.get("status") == "rejected" or ku_state(data)[0] != "in_force":
            continue
        if content not in first:
            continue
        for concept in {root_id(records, "concept", c) for c in data.get("about") or []}:
            said = " ".join(str(data.get("statement") or "").casefold().split())
            units[(concept, str(data.get("type")))].append((ku_id, content, said))
    out: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    seen: set[frozenset[str]] = set()
    cut = 0
    for _, members in sorted(units.items()):
        open_pairs = (
            (x, y)
            for x, y in combinations(sorted(members), 2)
            if x[1] != y[1]
            and x[2] != y[2]  # the same words cannot clash
            and (pair := frozenset((x[0], y[0]))) not in known
            and pair not in replaced
            and pair not in seen
        )
        # The closest wordings first: a clash is most often the same sentence with another value.
        # shortcut: every pair of a concept is compared, minutes from some thousands of units
        best = heapq.nlargest(
            CONCEPT_PAIRS + 1, open_pairs, key=lambda xy: fuzz.ratio(xy[0][2], xy[1][2])
        )
        cut += len(best) > CONCEPT_PAIRS
        for (ku_a, content_a, _), (ku_b, content_b, _) in best[:CONCEPT_PAIRS]:
            seen.add(frozenset((ku_a, ku_b)))
            a, b = first[content_a], first[content_b]
            out[_key(a, b)].append((ku_a, ku_b) if a < b else (ku_b, ku_a))
    if cut:
        warnings.append(
            f"{cut} concepts have more than {CONCEPT_PAIRS} pairs of units: the rest are not listed"
        )
    return out


def groups(pairs: Mapping[tuple[str, str], Pair], found: Sequence[Sequence[str]]) -> list[Group]:
    """Copies, versions and name families are joined into groups, strongest link first and never
    past 30 documents. Communities and unit pairs stay groups of their own: they would join
    everything to everything."""
    parent: dict[str, str] = {}
    size: dict[str, int] = defaultdict(lambda: 1)

    def top(doc: str) -> str:
        while parent.get(doc, doc) != doc:
            parent[doc] = parent.get(parent[doc], parent[doc])
            doc = parent[doc]
        return doc

    strong = [p for p in pairs.values() if p.strong]
    for pair in sorted(strong, key=lambda p: (-p.score, p.a, p.b)):
        a, b = top(pair.a), top(pair.b)
        if a != b and size[a] + size[b] <= GROUP_DOCS:
            parent[b] = a
            size[a] += size[b]
    joined: dict[str, set[str]] = defaultdict(set)
    inside: dict[str, list[Pair]] = defaultdict(list)
    for pair in strong:
        if top(pair.a) == top(pair.b):
            joined[top(pair.a)].update((pair.a, pair.b))
            inside[top(pair.a)].append(pair)
    out = [Group(sorted(docs), inside[root]) for root, docs in joined.items()]

    where = {doc: i for i, group in enumerate(out) for doc in group.docs}
    for key, pair in sorted(pairs.items()):
        if not pair.kus or pair in strong:
            continue
        a, b = key
        if a in where and where[a] == where.get(b):
            out[where[a]].pairs.append(pair)
        else:
            out.append(Group(list(dict.fromkeys(key)), [pair]))
    for members in found:
        if not any(set(members) <= set(group.docs) for group in out):
            linked = [
                pairs.get(_key(a, b)) or Pair(*_key(a, b), community=True)
                for a, b in combinations(members, 2)
            ]
            out.append(Group(list(members), linked))
    for group in out:
        group.pairs = sorted(group.pairs, key=lambda p: (-p.score, p.a, p.b))[:GROUP_PAIRS]
    return out


def as_json(group: Group) -> dict[str, Any]:
    return {
        "score": round(group.score, 3),
        "signals": group.signals,
        "docs": group.docs,
        "pairs": [
            {
                "a": p.a,
                "b": p.b,
                "exact": p.exact,
                "jaccard": p.jaccard,
                "name": p.name,
                "shared_fragments": p.shared_fragments,
                "kus": [list(k) for k in p.kus],
            }
            for p in group.pairs
        ],
    }


def dump(run: Mapping[str, Any]) -> bytes:
    return json.dumps(run, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
