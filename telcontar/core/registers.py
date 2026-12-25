"""The derived registers: Markdown views of the records, and the index of the tree.

Each renderer is a pure function of the records and the latest scan: the same base gives the same
bytes, so a register that did not change is not written again. Everything that comes from a
document is untrusted and stays on its own line, with no Markdown that could load or link.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from typing import Any

from telcontar.core.graph.current import ku_state, superseded_by
from telcontar.core.graph.lifecycle import effective_aliases, glossary, merged_into_root, root_id
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.safety.delimiter import neutralise_markers, one_line
from telcontar.core.state.knowledge import merged_field_rows

REGISTERS = ("decisions", "glossary", "actors", "chronology")
FILES = {
    **{name: f"{name}.md" for name in REGISTERS},
    "index": "INDEX.md",
    "manifest": "manifest.json",
}

_TEXT = {
    "en": {
        "decisions": "Decisions",
        "glossary": "Glossary",
        "actors": "Actors",
        "chronology": "Chronology",
        "index": "Index",
        "as_of": "As of the scan of {date}.",
        "none": "Nothing to list.",
        "proposed": "{n} proposed concepts await validation.",
        "date": "Date",
        "statement": "Decision",
        "by": "Decided by",
        "validity": "Validity",
        "source": "Source",
        "term": "Term",
        "aliases": "Also called",
        "definition": "Definition",
        "name": "Name",
        "kind": "Kind",
        "member": "Member of",
        "documents": "Documents",
        "event": "Event",
        "decision": "decision",
    },
    "fr": {
        "decisions": "Décisions",
        "glossary": "Glossaire",
        "actors": "Acteurs",
        "chronology": "Chronologie",
        "index": "Index",
        "as_of": "État au scan du {date}.",
        "none": "Rien à lister.",
        "proposed": "{n} concepts proposés attendent une validation.",
        "date": "Date",
        "statement": "Décision",
        "by": "Décidé par",
        "validity": "Validité",
        "source": "Source",
        "term": "Terme",
        "aliases": "Aussi appelé",
        "definition": "Définition",
        "name": "Nom",
        "kind": "Type",
        "member": "Membre de",
        "documents": "Documents",
        "event": "Événement",
        "decision": "décision",
    },
    "de": {
        "decisions": "Entscheidungen",
        "glossary": "Glossar",
        "actors": "Akteure",
        "chronology": "Chronologie",
        "index": "Index",
        "as_of": "Stand des Scans vom {date}.",
        "none": "Nichts aufzulisten.",
        "proposed": "{n} vorgeschlagene Begriffe warten auf eine Bestätigung.",
        "date": "Datum",
        "statement": "Entscheidung",
        "by": "Entschieden von",
        "validity": "Gültigkeit",
        "source": "Quelle",
        "term": "Begriff",
        "aliases": "Auch genannt",
        "definition": "Definition",
        "name": "Name",
        "kind": "Art",
        "member": "Mitglied von",
        "documents": "Dokumente",
        "event": "Ereignis",
        "decision": "Entscheidung",
    },
}


def _words(lang: str) -> dict[str, str]:
    return _TEXT.get(lang, _TEXT["en"])


def _cell(value: object, limit: int = 300) -> str:
    """Untrusted text as one table cell: no table break, no link, no image, no tag."""
    text = one_line(neutralise_markers(str(value or "")), limit)
    text = text.replace("\\", "\\\\").replace("|", "\\|").replace("[", "\\[")
    return text.replace("<", "&lt;")


def _table(headers: list[str], rows: list[list[str]], none: str) -> str:
    if not rows:
        return none + "\n"
    lines = [headers, ["---"] * len(headers), *rows]
    return "".join(f"| {' | '.join(line)} |\n" for line in lines)


def _scan(kb: KnowledgeBase) -> tuple[str | None, str]:
    last = kb.history.last("scan")
    if last is None:
        return None, "-"
    scan_id = last.data.get("scan_id")
    return scan_id if isinstance(scan_id, str) else None, last.at[:10]


def as_of(kb: KnowledgeBase, lang: str) -> str:
    """The line that dates a register."""
    return _words(lang)["as_of"].format(date=_scan(kb)[1])


def _page(kb: KnowledgeBase, lang: str, name: str, body: str) -> str:
    return f"# {_words(lang)[name]}\n\n{as_of(kb, lang)}\n\n{body}"


def documents(kb: KnowledgeBase) -> list[dict[str, Any]]:
    """The documents on disk at the latest scan, sorted by path."""
    scan_id = _scan(kb)[0]
    fields = kb.state.field_rows()
    sizes = {r["path"]: r["size"] for r in kb.state.query("SELECT path, size FROM fingerprints")}
    categories = {i: d.get("category") for i, d in kb.records.live("placement")}
    newer = superseded_by(kb.records)
    out = []
    for row in kb.state.documents_with_state(scan_id):
        if row["missing_since"] or row["ignored"]:
            continue
        merged = merged_field_rows(
            fields.get(("doc", row["doc_id"]), {}), fields.get(("content", row["content_id"]), {})
        )
        values = {
            name: str(json.loads(merged[name]["value_json"])) if name in merged else ""
            for name in ("type", "title", "date")
        }
        out.append(
            {
                "doc_id": row["doc_id"],
                "path": row["path"],
                "content_id": row["content_id"],
                "size": sizes.get(row["path"]),
                **values,
                "category": categories.get(row["doc_id"]),
                "superseded_by": newer.get(row["doc_id"]),
            }
        )
    return sorted(out, key=lambda d: d["path"])


def _sources(kb: KnowledgeBase) -> Callable[[dict[str, Any]], str]:
    """The path of the first document that holds the fragment a unit came from."""
    paths: dict[str, str] = {}
    for doc in documents(kb):
        paths.setdefault(doc["content_id"], doc["path"])

    def source(unit: dict[str, Any]) -> str:
        fragment = str((unit.get("provenance") or {}).get("fragment") or "")
        return paths.get(fragment.split("#")[0], "")

    return source


def _name(kb: KnowledgeBase, kind: str, record_id: str) -> str:
    data = kb.records.get(kind, root_id(kb.records, kind, record_id)) or {}
    return str(data.get("name") or "")


def _links(kb: KnowledgeBase, relation: str) -> list[tuple[str, str]]:
    return [
        (str(d.get("from")), str(d.get("to")))
        for _, d in kb.records.live("relation")
        if d.get("type") == relation and d.get("status") != "rejected" and not d.get("valid_to")
    ]


def _decision_units(kb: KnowledgeBase) -> list[tuple[str, dict[str, Any]]]:
    found = [
        (ku_id, data)
        for ku_id, data in kb.records.live("ku")
        if data.get("type") == "decision" and data.get("status") != "rejected"
    ]
    # dated first, in order; then the undated ones
    return sorted(
        found,
        key=lambda item: (
            not item[1].get("date"),
            str(item[1].get("date") or ""),
            str(item[1].get("statement")),
        ),
    )


def render_decisions(kb: KnowledgeBase, lang: str) -> str:
    words = _words(lang)
    source = _sources(kb)
    decided: dict[str, list[str]] = {}
    for unit, actor in _links(kb, "DECIDED_BY"):
        decided.setdefault(unit, []).append(_name(kb, "entity", actor))
    rows = [
        [
            _cell(data.get("date"), 20),
            _cell(data.get("statement"), 500),
            _cell(", ".join(sorted(filter(None, decided.get(ku_id, []))))),
            _cell(ku_state(data)[0], 30),
            _cell(source(data)),
        ]
        for ku_id, data in _decision_units(kb)
    ]
    headers = [words[k] for k in ("date", "statement", "by", "validity", "source")]
    return _page(kb, lang, "decisions", _table(headers, rows, words["none"]))


def render_glossary(kb: KnowledgeBase, lang: str) -> str:
    words = _words(lang)
    rows = [
        [
            _cell(row["pref_label"], 200),
            _cell(", ".join(row["alt_labels"])),
            _cell(row["definition"], 800),
        ]
        for row in glossary(kb.records)
    ]
    headers = [words[k] for k in ("term", "aliases", "definition")]
    body = _table(headers, rows, words["none"])
    proposed = sum(
        d.get("status") == "proposed" and not d.get("merged_into")
        for _, d in kb.records.live("concept")
    )
    if proposed:
        body += f"\n{words['proposed'].format(n=proposed)}\n"
    return _page(kb, lang, "glossary", body)


def render_actors(kb: KnowledgeBase, lang: str) -> str:
    words = _words(lang)
    children = merged_into_root(kb.records, "entity")
    member: dict[str, set[str]] = {}
    for person, organisation in _links(kb, "MEMBER_OF"):
        member.setdefault(root_id(kb.records, "entity", person), set()).add(
            _name(kb, "entity", organisation)
        )
    seen: Counter[str] = Counter()
    for relation in ("AUTHOR_OF", "MENTIONED_IN"):
        for actor, _ in _links(kb, relation):
            seen[root_id(kb.records, "entity", actor)] += 1
    rows = []
    for entity_id, data in kb.records.live("entity"):
        if data.get("merged_into") or data.get("status") == "rejected":
            continue
        kind = " / ".join(filter(None, (str(data.get("kind") or ""), data.get("org_kind"))))
        rows.append(
            [
                _cell(data.get("name"), 200),
                _cell(kind, 100),
                _cell(", ".join(effective_aliases(kb.records, "entity", entity_id, children))),
                _cell(", ".join(sorted(filter(None, member.get(entity_id, ()))))),
                str(seen[entity_id]),
            ]
        )
    rows.sort(key=lambda r: (r[0].casefold(), r))
    headers = [words[k] for k in ("name", "kind", "aliases", "member", "documents")]
    return _page(kb, lang, "actors", _table(headers, rows, words["none"]))


def render_chronology(kb: KnowledgeBase, lang: str) -> str:
    """Events and dated decisions."""
    words = _words(lang)
    lines = [
        (str(data.get("date") or ""), words["event"].casefold(), str(data.get("label") or ""))
        for _, data in kb.records.live("event")
        if data.get("status") != "rejected"
    ]
    lines += [
        (str(data.get("date")), words["decision"].casefold(), str(data.get("statement")))
        for _, data in _decision_units(kb)
        if data.get("date")
    ]
    lines.sort(key=lambda line: (not line[0], line))
    rows = [[_cell(date, 20), kind, _cell(text, 500)] for date, kind, text in lines]
    headers = [words[k] for k in ("date", "kind", "event")]
    return _page(kb, lang, "chronology", _table(headers, rows, words["none"]))


def render_index(kb: KnowledgeBase, lang: str) -> str:
    lines = [
        "  ".join(
            filter(
                None,
                (
                    one_line(d["path"], 400),
                    one_line(d["type"], 40),
                    d["date"][:10],
                    one_line(neutralise_markers(d["title"]), 120),
                ),
            )
        )
        for d in documents(kb)
    ]
    longest = max((len(run) for run in re.findall(r"`+", "\n".join(lines))), default=0)
    fence = "`" * max(3, longest + 1)
    body = f"{fence}text\n" + "".join(f"{line}\n" for line in lines) + f"{fence}\n"
    return _page(kb, lang, "index", body)


def render_manifest(kb: KnowledgeBase, lang: str) -> str:
    del lang  # a data file: no words of ours in it
    scan_id, at = _scan(kb)
    data = {
        "v": 1,
        "kb": {"id": kb.kb_id, "name": kb.settings.name, "profile": kb.settings.profile},
        "scan": {"scan_id": scan_id, "at": at},
        "documents": documents(kb),
    }
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


RENDERERS: dict[str, Callable[[KnowledgeBase, str], str]] = {
    "decisions": render_decisions,
    "glossary": render_glossary,
    "actors": render_actors,
    "chronology": render_chronology,
    "index": render_index,
    "manifest": render_manifest,
}
