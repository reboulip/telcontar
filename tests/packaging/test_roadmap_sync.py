"""The comparison of ROADMAP.md with the user's roadmap page (scripts/roadmap_sync.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("roadmap_sync", ROOT / "scripts" / "roadmap_sync.py")
assert _spec and _spec.loader
sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync)

ROADMAP = """# Roadmap
- *A convention, not an item.*
## Phase 41 — Speed (2.3.0)
- [x] BL1 · Fast start. [#12]
- [ ] BL2 · ◆ Gate G8 — release 2.3.0 [gate]
## Backlog (not scheduled)
### Quality, tests and docs
- BL3 · Fix the test.
"""


def _row(key: str, **data: Any) -> tuple[str, dict[str, Any]]:
    return key, {"id": key, "version": 3, "data": data}


def test_the_file_gives_the_fields_it_owns() -> None:
    items = sync.parse(ROADMAP)
    assert list(items) == ["BL1", "BL2", "BL3"]
    one = {"tech": "Fast start.", "phase": 41, "done": True, "gate": False, "issue": 12}
    assert items["BL1"] == one
    assert items["BL2"]["gate"] and not items["BL2"]["done"]
    assert (items["BL3"]["phase"], items["BL3"]["type"]) == (None, "quality")


def test_the_page_gives_the_decisions_and_receives_the_text() -> None:
    items = dict(
        [
            _row("BL1", label="BL1", tech="Old text.", phase=41, done=True, issue=12),
            _row("BL3", label="BL3", tech="Fix the test.", type="quality"),
            _row("BL9", label="BL9", applied="drop"),
            _row("i-1", note="Une idée dictée"),
        ]
    )
    choices = dict(
        [
            _row("BL3", decision="next", rank=1, type="windows"),
            _row("BL9", decision="drop"),
            _row("i-1", decision="next", rank=2),
        ]
    )
    comments = dict(
        [
            _row("c-1", item="BL3", by="user", text="Plus simple ?", at="1", seen=False),
            _row("c-2", item="BL3", by="user", text="Lu", at="2", seen=True),
        ]
    )
    said, behind = sync.compare(sync.parse(ROADMAP), items, choices, comments)
    assert behind == {
        "BL1": {"tech": "Fast start."}
    }  # BL3 is up to date, a missing field is no change
    assert said == [
        "DECISION BL3: none -> next | rank 1",
        "TYPE BL3: quality -> windows",
        "NEW IDEA i-1:  | Une idée dictée",
        "DECISION i-1: none -> next | rank 2",
        "COMMENT c-1 (version 3) on BL3: Plus simple ?",
        "FILE ONLY BL2: no card on the page",
        "NEXT SPRINT, in the user's order: BL3, i-1",
    ]


def test_the_real_roadmap_reads_without_a_double_label() -> None:
    assert sync.parse((ROOT / "ROADMAP.md").read_text(encoding="utf-8"))


def test_a_label_of_an_archived_phase_is_not_used_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "ROADMAP.md").write_text(ROADMAP, encoding="utf-8")
    archive = tmp_path / "docs" / "ROADMAP-ARCHIVE.md"
    archive.write_text("- [x] BL45 · Images.\n- [x] AP1 · Acceptance.\n", encoding="utf-8")
    empty = tmp_path / "empty"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    monkeypatch.setattr("sys.argv", ["roadmap_sync.py", *[str(empty)] * 3])
    sync.main()
    assert "Next free label: BL46" in capsys.readouterr().out
