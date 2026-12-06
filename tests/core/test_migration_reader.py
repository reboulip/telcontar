"""Reading a 1.x ``.organizer/`` folder: the fixture, bad files, and the path rules."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from telcontar.core.commands.migrate import choose_profile
from telcontar.core.migration import old_root, read_organizer, rebase, split_path

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/organizer-1x/sirh-S"


def test_the_fixture_is_read_in_full() -> None:
    legacy = read_organizer(FIXTURE / ".organizer")
    assert legacy.problems == []
    assert len(legacy.documents) == 136 and len(legacy.events) == 22
    assert len(legacy.archive) == 1
    journal = (FIXTURE / ".organizer/journal.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(legacy.journal) == len(journal) > 0
    assert legacy.memory is not None and "# telcontar memory" in legacy.memory
    assert legacy.target == "/home/demo/Projet SIRH"
    first = legacy.documents[0]
    assert len(first.checksum) == 64 and first.path.startswith("/home/demo/Projet SIRH/")
    assert {doc.status for doc in legacy.documents} == {"active", "quarantined", "archived"}
    assert all(role and kind for doc in legacy.documents for _, role, kind in doc.entities)


def test_a_missing_folder_content_is_reported_not_raised(tmp_path: Path) -> None:
    folder = tmp_path / ".organizer"
    folder.mkdir()
    legacy = read_organizer(folder)
    assert legacy.documents == [] and legacy.problems == ["registry.json is missing"]


def test_bad_files_are_reported_and_the_rest_is_still_read(tmp_path: Path) -> None:
    folder = tmp_path / ".organizer"
    folder.mkdir()
    good = "a" * 64
    (folder / "registry.json").write_text(
        json.dumps(
            {
                "documents": {
                    good: {"path": "/x/y/a.txt", "title": "A", "entities": [{"name": " Ann "}, 3]},
                    "b" * 64: {"title": "no path"},
                    "short": {"path": "/x/y/b.txt"},
                }
            }
        ),
        encoding="utf-8",
    )
    (folder / "events.jsonl").write_text('{"event_id": "e1"}\nnot json\n[1]\n', encoding="utf-8")
    (folder / "memory.md").write_bytes(b"\xff\xfe")
    legacy = read_organizer(folder)
    assert [d.checksum for d in legacy.documents] == [good]
    assert legacy.documents[0].entities == (("Ann", "mentioned", "person"),)
    assert len(legacy.events) == 1 and legacy.memory is None
    assert any("no path" in p or "has no path" in p for p in legacy.problems)
    assert any("bad checksum" in p for p in legacy.problems)
    assert any("line 2 is not JSON" in p for p in legacy.problems)
    assert any("line 3 is not an object" in p for p in legacy.problems)
    assert "memory.md: unreadable" in legacy.problems


def test_a_broken_registry_is_reported(tmp_path: Path) -> None:
    folder = tmp_path / ".organizer"
    folder.mkdir()
    (folder / "registry.json").write_text("{not json", encoding="utf-8")
    assert read_organizer(folder).problems == [
        "registry.json: unreadable or without a documents table"
    ]


# -- paths ---------------------------------------------------------------------------------------


def test_split_path_knows_both_styles() -> None:
    assert split_path("/home/me/a b/c.txt") == (False, ("home", "me", "a b", "c.txt"))
    assert split_path("C:\\Users\\Me\\a\\c.txt") == (True, ("C:", "Users", "Me", "a", "c.txt"))
    assert split_path("C:/Users/Me") == (True, ("C:", "Users", "Me"))
    assert split_path("\\\\server\\share\\a.txt") == (True, ("server", "share", "a.txt"))


def test_rebase() -> None:
    root = ("home", "me", "Proj")
    assert rebase("/home/me/Proj/a/b.txt", root) == "a/b.txt"
    assert rebase("/home/me/Proj", root) is None  # the folder itself is not a document
    assert rebase("/home/me/Other/a.txt", root) is None
    assert rebase("/home/me/proj/a.txt", root) is None  # POSIX keeps case
    windows = ("C:", "Users", "Me", "Proj")
    assert rebase("c:\\users\\me\\PROJ\\a\\b.txt", windows) == "a/b.txt"  # Windows folds case
    assert rebase("D:\\Users\\Me\\Proj\\a.txt", windows) is None


def test_the_old_root_comes_from_the_manifest_when_most_paths_are_below_it() -> None:
    paths = ["/home/demo/P/a/x.txt", "/home/demo/P/b/y.txt"]
    assert old_root(paths, "/home/demo/P", "whatever") == ("home", "demo", "P")
    assert old_root([*paths, "/else/z.txt"], "/home/demo/P", "x") == ("home", "demo", "P")
    assert old_root(["/a/x.txt", "/b/y.txt"], None, "x") is None  # nothing in common: no root


def test_without_a_usable_manifest_the_common_prefix_is_cut_at_the_base_name() -> None:
    paths = ["/home/demo/P/docs/a/x.txt", "/home/demo/P/docs/b/y.txt"]
    assert old_root(paths, None, "P") == ("home", "demo", "P")  # not ('home','demo','P','docs')
    assert old_root(paths, "/elsewhere", "P") == ("home", "demo", "P")  # target not a parent
    assert old_root(paths, None, "renamed") == ("home", "demo", "P", "docs")  # the known shortcut
    assert old_root([], None, "P") is None


def test_a_windows_old_root_is_found_without_case() -> None:
    paths = ["C:\\Users\\Me\\Proj\\a\\x.txt", "C:\\Users\\Me\\Proj\\b\\y.txt"]
    assert old_root(paths, None, "proj") == ("C:", "Users", "Me", "Proj")


@pytest.mark.parametrize(
    ("types", "expected"),
    [
        ({"support_copil": 3, "other": 1}, "is_it_project"),
        ({}, "generic"),
        ({"nothing_known": 5}, "generic"),
    ],
)
def test_the_profile_is_the_builtin_that_lists_most_types(
    types: dict[str, int], expected: str
) -> None:
    from collections import Counter

    assert choose_profile(Counter(types)) == expected
