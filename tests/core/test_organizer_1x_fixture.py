"""Integrity of the committed 1.x fixture (`tests/fixtures/organizer-1x/sirh-S`).

Reads only the committed files (stdlib). Asserts structure, not bytes: the generator output is not
byte-deterministic.
"""

from __future__ import annotations

import collections
import hashlib
import json
from pathlib import Path

import pytest

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "organizer-1x" / "sirh-S"
ORGANIZER = FIXTURE / ".organizer"
FIXED_ROOT = "/home/demo/Projet SIRH"
STATE_FILES = [
    *ORGANIZER.rglob("*"),
    FIXTURE / "INDEX.md",
    FIXTURE / "manifest.json",
    FIXTURE / "SUMMARY.md",
]


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _rebase(path: str) -> Path:
    assert path.startswith(FIXED_ROOT + "/"), path
    return FIXTURE / path.removeprefix(FIXED_ROOT + "/")


@pytest.fixture(scope="module")
def records() -> list[dict]:
    reg = json.loads((ORGANIZER / "registry.json").read_text(encoding="utf-8"))
    return list(reg["documents"].values())


def test_registry_counts(records: list[dict]) -> None:
    assert len(records) == 136
    status = collections.Counter(r["status"] for r in records)
    assert status == {"active": 133, "quarantined": 2, "archived": 1}
    assert all(r["provenance"] and r["entities"] is not None for r in records)
    roles = {e["role"] for r in records for e in r["entities"]}
    assert roles == {"author", "mentioned"}


def test_every_record_checksum_matches_its_file(records: list[dict]) -> None:
    for r in records:
        f = _rebase(r["path"])
        assert hashlib.sha256(f.read_bytes()).hexdigest() == r["checksum"], r["path"]
        assert (r["status"] == "active") == ("_quarantine" not in f.parts), r["path"]


def test_no_temp_root_left() -> None:
    files = [f for f in STATE_FILES if f.is_file()]
    assert len(files) > 10
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert "/tmp/" not in text and "tct-1x-fixture" not in text, f
    assert not any("tct-1x-fixture" in q.name for q in (FIXTURE / "_quarantine").iterdir())


def test_journal_quarantine_and_memory() -> None:
    journal = _jsonl(ORGANIZER / "journal.jsonl")
    quarantine = [e for e in journal if e["op_type"] == "quarantine"]
    assert len(quarantine) == 16  # 7 clutter + 6 exact copies + 2 versions + 1 archived
    assert all(_rebase(e["dst"]).is_file() for e in quarantine)
    assert sum(e["op_type"] == "memory_note" for e in journal) == 2
    assert len(list((FIXTURE / "_quarantine").iterdir())) == 16
    memory = (ORGANIZER / "memory.md").read_text(encoding="utf-8")
    assert memory.count("- [") == 2


def test_events_archive_plans_egress() -> None:
    assert len(_jsonl(ORGANIZER / "events.jsonl")) == 22
    assert len(_jsonl(ORGANIZER / "archive.jsonl")) == 1
    assert len(_jsonl(ORGANIZER / "egress.jsonl")) == 3
    assert len(list((ORGANIZER / "plans").glob("*.json"))) == 4
    assert (ORGANIZER / "graph.json").is_file()
