"""The manifest follows the schema and tells the truth about the files."""

from __future__ import annotations

import ast
import hashlib
import itertools
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

import jsonschema
import pytest

from benchmarks.corpusgen import groundtruth
from benchmarks.corpusgen.cache import PACKAGE_DIR
from benchmarks.corpusgen.corpora import CORPORA
from benchmarks.corpusgen.corpora.sirh import bank, quotas
from benchmarks.corpusgen.pipeline import build_plan

FORMATS = {"docx", "pptx", "xlsx", "pdf", "md", "txt", "eml", "csv", "png"}


@pytest.fixture(scope="module")
def plan():
    return build_plan(CORPORA["sirh"], "S", 42)


def _texts(unit, fmt: str) -> list[str]:
    heading = "" if fmt in ("csv", "xlsx", "eml") else unit.heading
    cells = [cell for row in unit.table for cell in row]
    return [heading, *unit.paragraphs, *cells, *unit.notes]


def test_manifest_is_valid(truth: dict) -> None:
    groundtruth.validate(truth)


def test_schema_rejects_an_unknown_field(truth: dict) -> None:
    broken = json.loads(json.dumps(truth))
    broken["documents"][0]["surprise"] = 1
    with pytest.raises(jsonschema.ValidationError):
        groundtruth.validate(broken)


def test_reference_check_catches_a_dangling_fragment(truth: dict) -> None:
    broken = json.loads(json.dumps(truth))
    broken["knowledge_units"][0]["fragment"] = "nowhere.docx#section=1"
    assert groundtruth.check_references(broken)


@pytest.mark.parametrize(("size", "count"), [("S", 150), ("M", 2000), ("L", 10000)])
def test_exact_counts(size: str, count: int) -> None:
    assert CORPORA["sirh"].sizes[size] == count
    pairs = quotas(count)
    assert len(pairs) == count
    assert {fmt for _, fmt in pairs} == FORMATS


def test_s_content(sirh_s: Path, truth: dict) -> None:
    documents = truth["documents"]
    files = [p for p in (sirh_s / "tree").rglob("*") if p.is_file()]
    assert len(documents) == len(files) == 150
    assert {d["format"] for d in documents} == FORMATS
    profile = {"communication_formelle", "releve_de_decision", "document_de_travail",
               "support_copil", "support_reunion", "draft_officiel", "notes", "echanges",
               "autre"}  # fmt: skip
    assert {d["type"] for d in documents} == profile
    languages = Counter(d["language"] for d in documents if d["language"])
    assert 0.10 <= languages["en"] / sum(languages.values()) <= 0.20
    mean = sum(len(d["fragment_list"]) for d in documents) / len(documents)
    assert 7 <= mean <= 9.5
    assert truth["knowledge_units"]
    assert any(f["poor"] for d in documents for f in d["fragment_list"])


def test_files_match_the_manifest_and_stay_small(sirh_s: Path, truth: dict) -> None:
    total = 0
    for document in truth["documents"]:
        data = (sirh_s / "tree" / document["path"]).read_bytes()
        assert document["content_id"] == "sha256:" + hashlib.sha256(data).hexdigest()
        assert document["size_bytes"] == len(data) <= 1_000_000
        total += len(data)
    assert total <= 20_000_000


def test_paths_are_portable(truth: dict) -> None:
    for document in truth["documents"]:
        path = document["path"]
        assert unicodedata.normalize("NFC", path) == path and len(path) <= 140
        for part in path.split("/"):
            assert not re.search(r'[<>:"\\|?*#]', part) and part == part.strip(" ")
            assert not part.endswith(".")


def test_fragment_sizes_are_never_ambiguous(truth: dict) -> None:
    """Poor or clearly not: a tokeniser that counts differently reaches the same merges."""
    for document in truth["documents"]:
        for fragment in document["fragment_list"]:
            assert not 22 <= fragment["words"] < 45, (document["path"], fragment)
        rich = sum(not f["poor"] for f in document["fragment_list"])
        assert document["fragments"] == (rich or min(len(document["fragment_list"]), 1))


def test_every_name_in_the_text_is_a_recorded_mention(plan) -> None:
    names = {v: p.id for p in plan.world.people for v in p.variants()}
    for organisation in plan.world.organisations:
        names |= {v: organisation.id for v in [organisation.name, *organisation.variants]}
    for doc in plan.docs:
        for unit in doc.units:
            text = " ".join(_texts(unit, doc.format))
            recorded = {m.entity for m in unit.mentions}
            assert not [v for v, e in names.items() if v in text and e not in recorded], doc.path
            for mention in unit.mentions:
                headers = vars(doc.email).values() if doc.email else []
                assert mention.surface in text + " " + str(list(headers)), (doc.path, mention)


def test_every_recorded_pii_value_is_in_the_file_content(plan) -> None:
    for doc in plan.docs:
        headers = str(vars(doc.email)) if doc.email else ""
        for unit in doc.units:
            text = " ".join(_texts(unit, doc.format)) + headers
            assert not [p for p in unit.pii if p.value not in text], doc.path


def test_personal_data_is_recorded_and_fictitious(plan) -> None:
    patterns = {
        "email": r"[\w.+-]+@[\w-]+\.\w+",
        "phone": r"\b0\d(?: \d\d){4}\b",
        "iban": r"\bFR\d\d(?: \w{1,4}){6}\b",
    }
    seen: Counter = Counter()
    for doc in plan.docs:
        for unit in doc.units:
            text = " ".join(_texts(unit, doc.format))
            for kind, pattern in patterns.items():
                recorded = {p.value for p in unit.pii if p.kind == kind}
                found = set(re.findall(pattern, text))
                assert found <= recorded, (doc.path, kind, found - recorded)
                seen[kind] += len(recorded)
                for value in recorded:
                    if kind == "email":
                        assert value.endswith(".example")
                    elif kind == "phone":
                        assert value.startswith("01 99 00 ")
                    else:
                        compact = value.replace(" ", "")
                        assert compact[4:9] == "99999"
                        digits = "".join(str(int(c, 36)) for c in compact[4:] + compact[:4])
                        assert int(digits) % 97 == 1
    assert all(seen[kind] for kind in patterns)


def test_knowledge_units_are_written_verbatim(plan) -> None:
    for doc in plan.docs:
        for unit in doc.units:
            for ku in unit.kus:
                assert ku.statement in unit.paragraphs, (doc.path, ku.id)


def test_unplanted_documents_are_not_near_duplicates(plan, truth: dict) -> None:
    """Near-duplicates must only be the planted ones (5-gram Jaccard below 0.5 otherwise)."""
    related = {frozenset((r["from"], r["to"])) for r in truth["relations"]}
    shingles = {}
    for doc in plan.docs:
        words = re.findall(r"\w+", " ".join(t for u in doc.units for t in _texts(u, doc.format)))
        grams = {tuple(words[i : i + 5]) for i in range(len(words) - 4)}
        if grams:
            shingles[doc.path] = grams
    close = [
        (a, b)
        for (a, x), (b, y) in itertools.combinations(shingles.items(), 2)
        if frozenset((a, b)) not in related and len(x & y) >= 0.5 * len(x | y)
    ]
    assert close == []


def test_both_languages_have_the_same_bank_entries() -> None:
    def shape(table: dict) -> dict:
        return {k: shape(v) if isinstance(v, dict) else None for k, v in table.items()}

    assert shape(bank()["fr"]) == shape(bank()["en"])


def test_the_factory_never_imports_the_product() -> None:
    """The ground truth must stay independent of the code it judges."""
    for source in PACKAGE_DIR.rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            roots = {name.split(".")[0] for name in names}
            assert not roots & {"telcontar", "server", "host", "config", "tests"}, source
