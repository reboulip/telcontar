"""Build the graph projection of a synthetic corpus from its ground truth.

The ground truth plays the role of the text records in ``.tct/records/``. Whatever the ground
truth does not hold but a real base would (discovered concepts, minor persons, provenance
values, location history) is filled in with a seeded generator and counted in ``stats``.

Standard library only: run it with any Python 3.12+.
"""

from __future__ import annotations

import gzip
import json
import pickle
import random
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CACHE = HERE / ".cache"

NODE_LABELS = (
    "Document",
    "Fragment",
    "Folder",
    "Category",
    "Concept",
    "Person",
    "Organisation",
    "Event",
    "KnowledgeUnit",
    "Bundle",
)
NODE_COLUMNS = ("id", "label", "alt", "kind", "date", "status")
EDGE_COLUMNS = (
    "src",
    "dst",
    "source",
    "producer",
    "confidence",
    "evidence",
    "valid_from",
    "valid_to",
    "status",
    "role",
)
# Labels that get a full-text index (the entry points of the dialogue journey).
SEARCH_LABELS = ("Document", "Concept", "Person", "Organisation", "Event", "KnowledgeUnit")

DOC_RELATIONS = {
    "duplicate_of": "DUPLICATE_OF",
    "near_duplicate_of": "NEAR_DUPLICATE_OF",
    "version_of": "VERSION_OF",
    "supersedes": "SUPERSEDES",
    "reuses_fragment": "REUSES_FRAGMENT",
    "contradicts": "CONTRADICTS",
}


@dataclass
class Projection:
    nodes: dict[str, list[tuple]] = field(default_factory=dict)
    edges: dict[tuple[str, str, str], list[tuple]] = field(default_factory=dict)
    params: dict[str, list] = field(default_factory=dict)
    stats: dict = field(default_factory=dict)

    @property
    def node_count(self) -> int:
        return sum(len(rows) for rows in self.nodes.values())

    @property
    def edge_count(self) -> int:
        return sum(len(rows) for rows in self.edges.values())

    def rel_types(self) -> dict[str, list[tuple[str, str]]]:
        types: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for rel, src, dst in self.edges:
            types[rel].append((src, dst))
        return dict(types)


def truth_path(size: str) -> Path:
    if size == "S":
        return REPO / "tests/fixtures/corpora/sirh-S/ground_truth.json.gz"
    return REPO / f"benchmarks/.cache/corpora/sirh-{size}-s42/ground_truth.json.gz"


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    return " ".join(text.split()) or None


class _Builder:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.nodes: dict[str, list[tuple]] = {label: [] for label in NODE_LABELS}
        self.edges: dict[tuple[str, str, str], dict[tuple[str, str], tuple]] = defaultdict(dict)
        self.synthetic: Counter[str] = Counter()

    def node(self, label, node_id, text, alt=None, kind=None, date=None, status="validated"):
        self.nodes[label].append((node_id, _clean(text), _clean(alt), kind, date, status))
        return node_id

    def edge(
        self,
        rel,
        src_label,
        src,
        dst_label,
        dst,
        *,
        fragment=None,
        quote=None,
        valid_from=None,
        valid_to=None,
        role=None,
        synthetic=False,
    ) -> None:
        bucket = self.edges[(rel, src_label, dst_label)]
        if (src, dst) in bucket:
            return
        roll = self.rng.random()
        status = "rejected" if roll < 0.02 else "validated" if roll < 0.2 else "proposed"
        evidence = None
        if fragment:
            evidence = json.dumps([{"fragment": fragment, "quote": quote}], ensure_ascii=False)
        bucket[(src, dst)] = (
            src,
            dst,
            self.rng.choice(("fulltext", "fulltext", "local_classifier", "human")),
            "synth-poc/1",
            round(0.5 + self.rng.random() / 2, 3),
            evidence,
            valid_from,
            valid_to,
            status,
            role,
        )
        if synthetic:
            self.synthetic[rel] += 1


def build(size: str, seed: int = 42) -> Projection:
    started = time.perf_counter()
    with gzip.open(truth_path(size), "rt", encoding="utf-8") as handle:
        truth = json.load(handle)
    parsed = time.perf_counter()
    b = _Builder(seed)
    rng = b.rng
    world = truth["world"]
    documents = truth["documents"]

    # --- world: organisations, persons, concepts, work packages, events, categories ---
    for org in world["organisations"]:
        b.node(
            "Organisation",
            org["id"],
            org["name"],
            " | ".join(org["variants"]),
            org["kind"],
        )
    for person in world["people"]:
        b.node("Person", person["id"], person["name"], " | ".join(person["variants"]))
        b.edge(
            "MEMBER_OF",
            "Person",
            person["id"],
            "Organisation",
            person["organisation"],
            valid_from=world["period"][0],
        )
    for concept in world["concepts"]:
        alt = " | ".join([concept["label_en"], *concept["alt_labels"]])
        b.node("Concept", concept["id"], concept["label"], alt, "concept")
    for concept in world["concepts"]:
        if concept["broader"]:
            b.edge("BROADER", "Concept", concept["id"], "Concept", concept["broader"])
    for package in world["work_packages"]:
        b.node("Concept", package["id"], package["label"], None, "work_package")
        for concept_id in package["concepts"]:
            b.edge("RELATED", "Concept", package["id"], "Concept", concept_id)
    for rel in world["relations"]:
        if rel["kind"] in ("LEADS", "SUPPLIES"):
            label = "Person" if rel["kind"] == "LEADS" else "Organisation"
            b.edge(
                rel["kind"],
                label,
                rel["from"],
                "Concept",
                rel["to"],
                valid_from=rel["valid_from"],
                valid_to=rel["valid_to"],
            )
    categories: set[str] = set()
    for path in [*world["taxonomy"], *(d["category"] for d in documents)]:
        parts = path.split("/")
        for depth in range(1, len(parts) + 1):
            name = "/".join(parts[:depth])
            if name in categories:
                continue
            categories.add(name)
            b.node("Category", f"cat:{name}", name)
            if depth > 1:
                parent = "/".join(parts[: depth - 1])
                b.edge("BROADER", "Category", f"cat:{name}", "Category", f"cat:{parent}")

    # --- synthetic fill: discovered concepts and minor persons ---
    world_concepts = [c["id"] for c in world["concepts"]]
    labels = {c["id"]: c["label"] for c in world["concepts"]}
    discovered = []
    for i in range(len(documents) // 5):
        parent = rng.choice(world_concepts)
        cid = f"c:d{i:05d}"
        word = rng.choice(("atelier", "règle", "flux", "interface", "contrôle", "reprise"))
        b.node("Concept", cid, f"{word} {labels[parent]} {i}", None, "concept", None, "proposed")
        discovered.append(cid)
        b.synthetic["Concept"] += 1
        if rng.random() < 0.7:
            b.edge("BROADER", "Concept", cid, "Concept", parent, synthetic=True)
    for cid in discovered:
        b.edge("RELATED", "Concept", cid, "Concept", rng.choice(discovered), synthetic=True)
    organisations = [o["id"] for o in world["organisations"]]
    minor = []
    first = ("Camille", "Hugo", "Manon", "Louis", "Chloé", "Nathan", "Zoé", "Théo")
    last = ("Garnier", "Lemaire", "Perrin", "Rousseau", "Collet", "Brunet", "Marty", "Aubert")
    for i in range(len(documents) // 20):
        pid = f"p:d{i:05d}"
        b.node("Person", pid, f"{rng.choice(first)} {rng.choice(last)} {i}", None, None, None)
        b.edge(
            "MEMBER_OF",
            "Person",
            pid,
            "Organisation",
            rng.choice(organisations),
            valid_to="2026-06-30" if rng.random() < 0.15 else None,
            synthetic=True,
        )
        minor.append(pid)
        b.synthetic["Person"] += 1

    # --- documents, folders, fragments, mentions ---
    folders: dict[str, str] = {}

    def folder(path: str) -> str:
        if path not in folders:
            folders[path] = f"folder:{len(folders):04d}"
            b.node("Folder", folders[path], path or "/")
        return folders[path]

    doc_ids: dict[str, str] = {}
    fragment_ids: dict[str, str] = {}
    all_fragments: list[str] = []
    for index, doc in enumerate(documents):
        did = f"doc:{index:05d}"
        doc_ids[doc["path"]] = did
        b.node("Document", did, doc["title"], doc["path"], doc["type"], doc["date"])
        parent = doc["path"].rpartition("/")[0]
        b.edge(
            "LOCATED_IN",
            "Document",
            did,
            "Folder",
            folder(parent),
            valid_from=doc["fs_mtime"][:10],
        )
        if rng.random() < 0.05:  # location history: the document was moved once
            b.edge(
                "LOCATED_IN",
                "Document",
                did,
                "Folder",
                folder("A trier"),
                valid_from=doc["date"],
                valid_to=doc["fs_mtime"][:10],
                synthetic=True,
            )
        b.edge("CLASSIFIED_IN", "Document", did, "Category", f"cat:{doc['category']}")
        for author in doc["authors"]:
            b.edge("AUTHOR_OF", "Person", author, "Document", did)
        for cid in rng.sample(discovered, min(len(discovered), rng.randint(0, 3))):
            b.edge("ABOUT", "Document", did, "Concept", cid, synthetic=True)

        pieces = doc["fragment_list"]
        for number, piece in enumerate(pieces):
            if piece["merged_into"] is not None:
                continue
            fid = f"frag:{index:05d}:{number:03d}"
            ref = f"{doc['path']}#{piece['locator']}"
            fragment_ids[ref] = fid
            all_fragments.append(fid)
            b.node("Fragment", fid, piece["locator"], None, None, None)
            b.edge("PART_OF", "Fragment", fid, "Document", did)
            if rng.random() < 0.1:
                b.edge("ABOUT", "Fragment", fid, "Concept", rng.choice(discovered), synthetic=True)
        for piece in pieces:  # references to merged fragments resolve to their host
            if piece["merged_into"] is not None:
                host = fragment_ids.get(f"{doc['path']}#{piece['merged_into']}")
                if host:
                    fragment_ids[f"{doc['path']}#{piece['locator']}"] = host
        for mention in doc["mentions"]:
            fid = fragment_ids.get(mention["fragment"])
            if fid is None or mention["kind"] == "date":
                continue
            label = "Person" if mention["kind"] == "person" else "Organisation"
            b.edge(
                "MENTIONED_IN",
                label,
                mention["entity"],
                "Fragment",
                fid,
                fragment=fid,
                quote=mention["surface"],
            )
        if minor and rng.random() < 0.3:
            own = [f for f in all_fragments[-len(pieces) :] if f.startswith(f"frag:{index:05d}")]
            if own:
                b.edge(
                    "MENTIONED_IN",
                    "Person",
                    rng.choice(minor),
                    "Fragment",
                    rng.choice(own),
                    synthetic=True,
                )

    # --- knowledge units ---
    fragment_doc = {fid: f"doc:{fid[5:10]}" for fid in all_fragments}
    ku_ids = {ku["id"] for ku in truth["knowledge_units"]}
    unresolved = 0
    for ku in truth["knowledge_units"]:
        b.node(
            "KnowledgeUnit",
            ku["id"],
            ku["statement"],
            None,
            ku["type"],
            ku["date"],
            ku["validity"],
        )
        fid = fragment_ids.get(ku["fragment"])
        if fid is None:
            unresolved += 1
        else:
            b.edge("EXTRACTED_FROM", "KnowledgeUnit", ku["id"], "Fragment", fid, fragment=fid)
        for cid in ku["about"]:
            b.edge("ABOUT", "KnowledgeUnit", ku["id"], "Concept", cid, fragment=fid)
            if fid:
                b.edge("ABOUT", "Document", fragment_doc[fid], "Concept", cid, fragment=fid)
        for pid in ku["decided_by"]:
            b.edge("DECIDED_BY", "KnowledgeUnit", ku["id"], "Person", pid, fragment=fid)
    for pair in truth["contradictions"]:
        if pair["ku_a"] in ku_ids and pair["ku_b"] in ku_ids:
            b.edge("CONTRADICTS", "KnowledgeUnit", pair["ku_a"], "KnowledgeUnit", pair["ku_b"])
    for kid in sorted(ku_ids):
        if kid.endswith(":old") and kid[:-3] + "new" in ku_ids:
            b.edge("REPLACES", "KnowledgeUnit", kid[:-3] + "new", "KnowledgeUnit", kid)

    # --- document relations and bundles ---
    for rel in truth["relations"]:
        src, dst = doc_ids.get(rel["from"]), doc_ids.get(rel["to"])
        if src and dst:
            b.edge(DOC_RELATIONS[rel["kind"]], "Document", src, "Document", dst)
    for bundle in truth["bundles"]:
        bid = f"bundle:{bundle['id']}"
        b.node("Bundle", bid, bundle["id"], None, None, None, "proposed")
        canonical = None
        for member in bundle["members"]:
            did = doc_ids.get(member["doc"])
            if not did:
                continue
            canonical = did if member["role"] == "canonical" else canonical
            b.edge("MEMBER_OF", "Document", did, "Bundle", bid, role=member["role"])
        for member in bundle["members"]:
            did = doc_ids.get(member["doc"])
            if member["role"] == "complementary" and did and canonical:
                b.edge("COMPLEMENTS", "Document", did, "Document", canonical)

    # --- events ---
    for event in world["events"]:
        b.node("Event", event["id"], event["label"], None, event["type"], event["date"])
        for cid in event["about"]:
            b.edge("ABOUT", "Event", event["id"], "Concept", cid)
        for pid in rng.sample([p["id"] for p in world["people"]], 3):
            b.edge("INVOLVES", "Event", event["id"], "Person", pid, synthetic=True)
        b.edge(
            "INVOLVES",
            "Event",
            event["id"],
            "Organisation",
            rng.choice(organisations),
            synthetic=True,
        )
        for fid in rng.sample(all_fragments, 3):
            b.edge("SOURCED_BY", "Event", event["id"], "Fragment", fid, synthetic=True)

    edges = {key: list(rows.values()) for key, rows in sorted(b.edges.items()) if rows}
    projection = Projection(nodes=b.nodes, edges=edges)
    projection.params = _params(projection, world, discovered, seed)
    by_type: Counter[str] = Counter()
    for (rel, _, _), rows in edges.items():
        by_type[rel] += len(rows)
    projection.stats = {
        "size": size,
        "seed": seed,
        "documents": len(documents),
        "nodes": projection.node_count,
        "relations": projection.edge_count,
        "nodes_by_label": {label: len(rows) for label, rows in b.nodes.items()},
        "relations_by_type": dict(sorted(by_type.items())),
        "synthetic_fill": dict(sorted(b.synthetic.items())),
        "synthetic_values": "source, producer, confidence, status on every relation",
        "ku_with_unresolved_fragment": unresolved,
        "ground_truth_parse_s": round(parsed - started, 2),
        "projection_build_s": round(time.perf_counter() - parsed, 2),
    }
    return projection


def _params(projection: Projection, world: dict, discovered: list[str], seed: int) -> dict:
    """The same query parameters for every engine."""
    rng = random.Random(seed + 1)
    docs = [row[0] for row in projection.nodes["Document"]]
    kus = [row[0] for row in projection.nodes["KnowledgeUnit"]]
    people = [p["id"] for p in world["people"]]
    concepts = [c["id"] for c in world["concepts"]]
    superseding = [r[0] for r in projection.edges[("SUPERSEDES", "Document", "Document")]]
    folders = [row[0] for row in projection.nodes["Folder"]]
    terms = [
        "paie",
        "comité de pilotage",
        "reprise des données",
        "habilitations",
        "portail collaborateur",
        "Marchand",
        "recette",
        "authentification unique",
        "gestion des absences",
        "formation",
    ]
    return {
        # Half hub concepts (the worst case), half small discovered concepts.
        "concept": [x for pair in zip(concepts, rng.sample(discovered, 16)) for x in pair],
        "hub_concept": concepts,
        "pair": [(rng.choice(people), rng.choice(kus)) for _ in range(100)],
        "superseding": rng.sample(superseding, min(100, len(superseding))),
        "document": rng.sample(docs, min(100, len(docs))),
        "work_package": [w["id"] for w in world["work_packages"]],
        "folder": rng.sample(folders, min(40, len(folders))),
        "term": terms,
    }


def load_or_build(size: str, rebuild: bool = False) -> Projection:
    """Return the cached projection, building it when missing or older than its inputs."""
    cached = CACHE / f"projection-{size}.pickle"
    inputs = max(truth_path(size).stat().st_mtime, Path(__file__).stat().st_mtime)
    if not rebuild and cached.exists() and cached.stat().st_mtime > inputs:
        with cached.open("rb") as handle:
            return Projection(**pickle.load(handle))  # noqa: S301 - our own cache file
    projection = build(size)
    CACHE.mkdir(parents=True, exist_ok=True)
    with cached.open("wb") as handle:
        pickle.dump(vars(projection), handle, protocol=pickle.HIGHEST_PROTOCOL)
    return projection


if __name__ == "__main__":
    import sys

    for name in sys.argv[1:] or ["S"]:
        print(json.dumps(load_or_build(name, rebuild=True).stats, indent=2, ensure_ascii=False))
