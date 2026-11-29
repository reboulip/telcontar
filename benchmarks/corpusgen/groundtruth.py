"""Build, check and serialise ``ground_truth.json.gz`` (schema: ``schema.json``).

A document is keyed by its POSIX, NFC path relative to ``tree/``; a fragment is
``<path>#<locator>``.
"""

from __future__ import annotations

import dataclasses
import gzip
import hashlib
import json
import struct
import zlib
from functools import cache
from pathlib import Path
from typing import Any

import jsonschema

from benchmarks.corpusgen import GENERATOR_VERSION
from benchmarks.corpusgen.model import DocSpec, Plan, World
from benchmarks.corpusgen.pipeline import Rendered

SCHEMA_PATH = Path(__file__).with_name("schema.json")


def _world(world: World) -> dict[str, Any]:
    data = dataclasses.asdict(world)
    data["period"] = list(world.period)
    data["people"] = [
        {
            "id": p.id,
            "name": p.name,
            "variants": p.variants(),
            "roles": [p.role],
            "organisation": p.organisation,
            "email": p.email,
            "phone": p.phone,
        }
        for p in world.people
    ]
    data["relations"] = [
        {
            "kind": r.kind,
            "from": r.source,
            "to": r.target,
            "valid_from": r.valid_from,
            "valid_to": r.valid_to,
        }
        for r in world.relations
    ]
    return data


def _document(spec: DocSpec, rendered: Rendered) -> dict[str, Any]:
    pii: list[dict[str, str]] = []
    mentions: list[dict[str, str]] = []
    seen: set[tuple[str, ...]] = set()
    # strict=False: a document without text has units but no locators
    for locator, unit in zip(rendered.unit_locators, spec.units, strict=False):
        ref = f"{spec.path}#{locator}"
        for m in unit.mentions:
            if (m.entity, m.surface, ref) not in seen:
                seen.add((m.entity, m.surface, ref))
                mentions.append(
                    {"entity": m.entity, "kind": m.kind, "surface": m.surface, "fragment": ref}
                )
        people = [("person", m.surface) for m in unit.mentions if m.kind == "person"]
        for kind, value in [(p.kind, p.value) for p in unit.pii] + people:
            if (kind, value, ref) not in seen:
                seen.add((kind, value, ref))
                pii.append({"kind": kind, "value": value, "fragment": ref})

    meta = spec.metadata
    embedded = None
    if spec.format in ("docx", "pptx", "xlsx", "pdf") and not spec.expected_failure:
        embedded = {
            "title": meta.title,
            "author": meta.author,
            "created": meta.created,
            "modified": meta.modified if spec.format != "pdf" else meta.created,
            "last_modified_by": meta.last_modified_by if spec.format != "pdf" else None,
        }
    return {
        "path": spec.path,
        "content_id": rendered.content_id,
        "size_bytes": rendered.size_bytes,
        "format": spec.format,
        "type": spec.type,
        "generic_type": spec.generic_type,
        "template": spec.template,
        "language": spec.language,
        "category": spec.category,
        "date": spec.date,
        "title": spec.title,
        "authors": spec.authors,
        "fs_mtime": spec.fs_mtime,
        "embedded_metadata": embedded,
        "embedded_metadata_wrong": spec.metadata_wrong,
        "sensitivity": spec.sensitivity,
        "pii": pii,
        "mentions": mentions,
        "fragment_list": [dataclasses.asdict(f) for f in rendered.fragments],
        "fragments": rendered.merged_count,
        "expected_failure": spec.expected_failure,
        "has_text": bool(rendered.fragments),
        "value_class": spec.value_class,
    }


def build(plan: Plan, rendered: dict[str, Rendered], profile: str, manifest_only: bool) -> dict:
    paths = {doc.key: doc.path for doc in plan.docs}
    knowledge_units = []
    ku_fragment: dict[str, str] = {}
    for doc in plan.docs:
        if doc.copy_of:
            continue
        locators = rendered[doc.key].unit_locators
        for locator, unit in zip(locators, doc.units, strict=False):
            for ku in unit.kus:
                ku_fragment[ku.id] = f"{doc.path}#{locator}"
                knowledge_units.append(
                    {**dataclasses.asdict(ku), "fragment": ku_fragment[ku.id]},
                )
    return {
        "corpus": plan.corpus,
        "size": plan.size,
        "seed": plan.seed,
        "generator_version": GENERATOR_VERSION,
        "profile": profile,
        "manifest_only": manifest_only,
        "world": _world(plan.world),
        "documents": [_document(doc, rendered[doc.key]) for doc in plan.docs],
        "relations": [
            {"kind": r.kind, "from": paths[r.source], "to": paths[r.target]} for r in plan.relations
        ],
        "bundles": [
            {"id": b.id, "members": [{"doc": paths[k], "role": role} for k, role in b.members]}
            for b in plan.bundles
        ],
        "contradictions": [dataclasses.asdict(c) for c in plan.contradictions],
        "knowledge_units": knowledge_units,
        "questions": [
            {
                "q": q.q,
                "answer": q.answer,
                "sources": [ku_fragment[k] for k in q.kus],
                "superseded_sources": [ku_fragment[k] for k in q.superseded_kus],
            }
            for q in plan.questions
        ],
        "phenomena_summary": plan.phenomena_summary,
        "empty_dirs": plan.empty_dirs,
        "plan_check_cases": [dataclasses.asdict(c) for c in plan.plan_check_cases],
        "clutter": [
            {
                "path": c.path,
                "kind": c.kind,
                "size_bytes": len(c.data),
                "content_id": "sha256:" + hashlib.sha256(c.data).hexdigest(),
                "fs_mtime": c.fs_mtime,
            }
            for c in plan.clutter
        ],
    }


@cache
def _validator() -> Any:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


def validate(truth: dict) -> None:
    """Raise if ``truth`` breaks the schema or points at something that does not exist."""
    _validator().validate(truth)
    problems = check_references(truth)
    if problems:
        raise ValueError("ground truth is inconsistent: " + "; ".join(problems[:10]))


def check_references(truth: dict) -> list[str]:
    docs = {d["path"]: d for d in truth["documents"]}
    fragments = {f"{p}#{f['locator']}" for p, d in docs.items() for f in d["fragment_list"]}
    world = truth["world"]
    people = {p["id"] for p in world["people"]}
    orgs = {o["id"] for o in world["organisations"]}
    concepts = {c["id"] for c in world["concepts"]}
    kus = {k["id"] for k in truth["knowledge_units"]}
    problems: list[str] = []

    def need(value: str, known: set[str] | dict, what: str) -> None:
        if value not in known:
            problems.append(f"unknown {what} {value!r}")

    if len(docs) != len(truth["documents"]):
        problems.append("duplicate document path")
    if len(kus) != len(truth["knowledge_units"]):
        problems.append("duplicate knowledge-unit id")
    for doc in docs.values():
        need(doc["category"], set(world["taxonomy"]), "category")
        for author in doc["authors"]:
            need(author, people, "author")
        for item in (*doc["mentions"], *doc["pii"]):
            need(item["fragment"], fragments, "fragment")
        for mention in doc["mentions"]:
            if mention["kind"] != "date":
                need(mention["entity"], people if mention["kind"] == "person" else orgs, "entity")
    for relation in (*truth["relations"],):
        need(relation["from"], docs, "document")
        need(relation["to"], docs, "document")
    for bundle in truth["bundles"]:
        for member in bundle["members"]:
            need(member["doc"], docs, "document")
    for ku in truth["knowledge_units"]:
        need(ku["fragment"], fragments, "fragment")
        for about in ku["about"]:
            need(about, concepts, "concept")
        for decider in ku["decided_by"]:
            need(decider, people, "person")
    for item in truth["contradictions"]:
        need(item["ku_a"], kus, "knowledge unit")
        need(item["ku_b"], kus, "knowledge unit")
        need(item["concept"], concepts, "concept")
    for question in truth["questions"]:
        for source in (*question["sources"], *question["superseded_sources"]):
            need(source, fragments, "fragment")
    return problems


def dump(truth: dict) -> bytes:
    """Indented JSON, gzipped with a fixed header (no name, no time, no OS)."""
    data = (json.dumps(truth, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    deflate = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    body = deflate.compress(data) + deflate.flush()
    trailer = struct.pack("<II", zlib.crc32(data), len(data) & 0xFFFFFFFF)
    return b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff" + body + trailer


def load(data: bytes) -> dict:
    return json.loads(gzip.decompress(data))
