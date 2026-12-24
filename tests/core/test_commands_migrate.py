"""``kb.migrate``: the 1.x fixture becomes a 2.x base, once, and survives an interruption."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.commands import migrate as migrate_module
from telcontar.core.errors import ErrorCode, TctError
from tests.support.repository import tree_snapshot
from tests.support.scan import base_of, open_client, scan_result

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/organizer-1x/sirh-S"
COUNTS = {
    "documents": 136, "quarantined": 2, "archived": 1, "entities": 31, "relations": 900,
    "events": 22, "archive_entries": 1, "skipped": 0,
}  # fmt: skip


class Interrupted(BaseException):
    """Stands for a crash (a BaseException, so nothing in the engine swallows it)."""


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A copy of the 1.x fixture, in a folder that is not named like the one 1.x organised."""
    copy = tmp_path / "copy of sirh"
    shutil.copytree(FIXTURE, copy)
    return copy


async def migrate(client: InProcessClient, root: Path, **params: Any) -> dict[str, Any]:
    return await client.call("kb.migrate", {"path": str(root), **params})


def outside_state(root: Path) -> dict[str, tuple[int, str]]:
    """The tree except what the migration may change: ``.tct`` and the ``.organizer*`` folders."""
    return {
        rel: stat
        for rel, stat in tree_snapshot(root).items()
        if not rel.startswith((".tct/", ".organizer"))
    }


async def view(client: InProcessClient, root: Path) -> dict[str, Any]:
    """What a migrated base holds, without ids that change from one run to the next."""
    kb = base_of(client, (await client.open_kb(root))["kb_id"])
    docs = kb.state.query("SELECT path, content_id, quarantined FROM documents ORDER BY path")
    fields = kb.state.query(
        "SELECT owner_kind, name, value_json, source, confidence FROM fields "
        "ORDER BY owner_id, name"
    )
    return {
        "docs": [tuple(r) for r in docs],
        "fields": sorted(tuple(r) for r in fields),
        "entities": sorted(rid for rid, _ in kb.records.live("entity")),
        "relations": sorted(rid for rid, _ in kb.records.live("relation")),
        "events": sorted(rid for rid, _ in kb.records.live("event")),
        "history": sorted(
            (e.kind, "" if e.kind == "init" else e.summary)
            for e in kb.history.query(limit=500, order="asc").events
        ),
    }


# -- preview -------------------------------------------------------------------------------------


async def test_a_dry_run_reads_and_counts_and_changes_nothing(
    client: InProcessClient, root: Path
) -> None:
    before = tree_snapshot(root)
    result = await migrate(client, root, dry_run=True)
    assert result["status"] == "preview" and result["kb_id"] is None
    assert result["counts"] == COUNTS and result["profile"] == "is_it_project"
    assert result["problems"] == [] and result["renamed_to"] is None
    assert tree_snapshot(root) == before and not (root / ".tct").exists()


async def test_the_quarantine_moves_are_computed_not_made(
    client: InProcessClient, root: Path
) -> None:
    result = await migrate(client, root, dry_run=True)
    assert result["quarantine_plan"] == "pending"
    moves = {m["source"]: m["to"] for m in result["quarantine_moves"]}
    assert len(moves) == len(list((root / "_quarantine").rglob("*")))
    assert moves["_quarantine/Thumbs.db"] == ".tct/bin/migrated-1x/Nouveau dossier/Thumbs.db"
    assert (
        moves["_quarantine/Thumbs_1.db"] == ".tct/bin/migrated-1x/Communication/Diffusion/Thumbs.db"
    )
    assert all(to.startswith(".tct/bin/migrated-1x/") for to in moves.values())
    await migrate(client, root)
    assert not (root / ".tct/bin").exists() and (root / "_quarantine/Thumbs.db").is_file()


async def test_a_profile_can_be_chosen_and_must_exist(client: InProcessClient, root: Path) -> None:
    assert (await migrate(client, root, dry_run=True, profile="generic"))["profile"] == "generic"
    with pytest.raises(TctError) as caught:
        await migrate(client, root, profile="nope")
    assert caught.value.code == ErrorCode.invalid_argument and not (root / ".tct").exists()


# -- the migration -------------------------------------------------------------------------------


async def test_every_1x_record_is_there_with_migrated_provenance(
    client: InProcessClient, root: Path
) -> None:
    registry = json.loads((root / ".organizer/registry.json").read_text(encoding="utf-8"))
    result = await migrate(client, root)
    assert result["status"] == "migrated" and result["counts"] == COUNTS
    assert result["renamed_to"].startswith(".organizer.migrated-")
    kb = base_of(client, (await client.open_kb(root))["kb_id"])
    contents = {r["content_id"] for r in kb.state.query("SELECT content_id FROM contents")}
    assert contents == {f"sha256:{c}" for c in registry["documents"]}
    for row in kb.state.query("SELECT * FROM fields WHERE owner_kind = 'content'"):
        assert (row["source"], row["producer"], row["confidence"]) == (
            "migrated_1x",
            "telcontar-1.x",
            0.6,
        )
    names = {r["name"] for r in kb.state.query("SELECT DISTINCT name FROM fields")}
    assert {"title", "type", "summary", "date", "author", "purpose"} <= names
    assert "provenance" not in names  # renamed: it would clash with per-field provenance
    quarantined = kb.state.query("SELECT path FROM documents WHERE quarantined = 1")
    assert len(quarantined) == 2 and all(r["path"].startswith("_quarantine/") for r in quarantined)
    sizes = {r["content_id"]: r["size"] for r in kb.state.query("SELECT * FROM contents")}
    assert all(size > 0 for size in sizes.values())  # read from the files, not left at 0


async def test_the_values_follow_the_profile_and_nothing_is_stored_stale(
    client: InProcessClient, root: Path
) -> None:
    await migrate(client, root)
    opened = await client.open_kb(root)
    status = await client.call("kb.status", {"kb": opened["kb_id"]})
    assert (
        status["knowledge"]["levels"]["L2"] == 136 and status["knowledge"]["markers"]["stale"] == 0
    )
    listed = await client.call("doc.list", {"kb": opened["kb_id"], "limit": 500})
    assert {item["state"] for item in listed["items"]} == {"unchanged"}  # nothing scanned yet
    shown = await client.call(
        "doc.get", {"kb": opened["kb_id"], "doc": listed["items"][0]["doc_id"]}
    )
    assert shown["fields"]["title"]["source"] == "migrated_1x"
    assert shown["fields"]["title"]["stale"] == []


async def test_the_logs_the_memory_and_the_history_are_kept(
    client: InProcessClient, root: Path
) -> None:
    original = {n: (root / ".organizer" / n).read_bytes() for n in ("memory.md", "journal.jsonl")}
    await migrate(client, root)
    assert (root / ".tct/memory.md").read_bytes() == original["memory.md"]
    legacy = root / ".tct/journal/legacy"
    assert (legacy / "journal-1x.jsonl").read_bytes() == original["journal.jsonl"]
    assert (legacy / "egress.jsonl").is_file() and len(list((legacy / "plans").iterdir())) == 4
    renamed = next(root.glob(".organizer.migrated-*"))
    assert (renamed / "registry.json").is_file()  # renamed, never deleted
    opened = await client.open_kb(root)
    kinds = [
        e["kind"]
        for e in (await client.call("kb.log", {"kb": opened["kb_id"], "limit": 100}))["events"]
    ]
    assert kinds.count("migration") == 1 and kinds.count("archived_1x") == 1
    assert "migrated_from" in (root / ".tct/kb.toml").read_text(encoding="utf-8")


async def test_an_existing_memory_file_is_never_overwritten(
    client: InProcessClient, root: Path
) -> None:
    (root / ".tct").mkdir()
    (root / ".tct/memory.md").write_text("mine", encoding="utf-8")
    await migrate(client, root)
    assert (root / ".tct/memory.md").read_text(encoding="utf-8") == "mine"


async def test_only_the_tct_and_organizer_folders_change(
    client: InProcessClient, root: Path
) -> None:
    before = outside_state(root)
    await migrate(client, root)
    assert outside_state(root) == before


async def test_a_scan_after_the_migration_finds_nothing_new_that_1x_knew(
    client: InProcessClient, root: Path
) -> None:
    registry = json.loads((root / ".organizer/registry.json").read_text(encoding="utf-8"))
    known = {
        Path(d["path"]).relative_to("/home/demo/Projet SIRH").as_posix()
        for d in registry["documents"].values()
    }
    await migrate(client, root)
    kb_id = (await client.open_kb(root))["kb_id"]
    await scan_result(client, kb_id)
    items = (await client.call("doc.list", {"kb": kb_id, "limit": 500, "state": ["new"]}))["items"]
    assert items and not ({i["path"] for i in items} & known)
    assert not any(i["path"].startswith((".organizer", ".tct")) for i in items)
    listed = (await client.call("doc.list", {"kb": kb_id, "limit": 500}))["items"]
    assert len([i for i in listed if i["path"] in known]) == len(known)


async def test_a_value_a_scan_replaces_stays_as_a_proposal(
    client: InProcessClient, root: Path
) -> None:
    await migrate(client, root)
    kb_id = (await client.open_kb(root))["kb_id"]
    await scan_result(client, kb_id, prequalify=True)  # embedded (0.8) outweighs migrated (0.6)
    kept = [
        proposal
        for _, data in base_of(client, kb_id).records.live("content")
        for proposals in data.get("proposals", {}).values()
        for proposal in proposals
    ]
    assert kept and {p["source"] for p in kept} == {"migrated_1x"}  # e.g. the author names
    first = (await client.call("doc.list", {"kb": kb_id, "limit": 1}))["items"][0]
    shown = await client.call("doc.get", {"kb": kb_id, "doc": first["doc_id"]})
    assert shown["fields"]["title"]["source"] == "embedded"  # the displayed value follows MEC-05
    assert shown["fields"]["summary"]["source"] == "migrated_1x"  # nothing stronger found


# -- idempotence and interruption ----------------------------------------------------------------


async def test_a_second_run_does_nothing(client: InProcessClient, root: Path) -> None:
    await migrate(client, root)
    state, tree = await view(client, root), tree_snapshot(root)
    again = await migrate(client, root)
    assert again["status"] == "nothing_to_do" and again["counts"] == COUNTS
    assert await view(client, root) == state and tree_snapshot(root) == tree


@pytest.mark.parametrize("step", ["init", "records", "logs", "history"])
async def test_an_interrupted_run_resumes_to_the_same_result(
    client: InProcessClient, root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    reference = tmp_path / "reference"
    shutil.copytree(FIXTURE, reference)
    await migrate(client, reference)
    expected = await view(client, reference)

    def crash(name: str) -> None:
        if name == step:
            raise Interrupted(name)

    monkeypatch.setattr(migrate_module, "_after_step", crash)
    with pytest.raises(Interrupted):
        await migrate(client, root)
    monkeypatch.undo()
    assert (root / ".organizer/registry.json").is_file()  # not renamed yet
    result = await migrate(client, root)
    assert result["status"] == "resumed" and result["counts"] == COUNTS
    assert await view(client, root) == expected
    assert (await migrate(client, root))["status"] == "nothing_to_do"


async def test_a_crash_in_the_middle_of_init_still_resumes(
    client: InProcessClient, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = migrate_module.init_base

    def crash(*args: Any, **kwargs: Any) -> Any:
        real(*args, **kwargs)
        raise Interrupted("after kb.toml")

    monkeypatch.setattr(migrate_module, "init_base", crash)
    with pytest.raises(Interrupted):
        await migrate(client, root)
    monkeypatch.undo()
    assert (await migrate(client, root))["status"] == "resumed"


async def test_a_rename_that_is_blocked_is_finished_by_the_next_run(
    client: InProcessClient, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def blocked(*args: Any) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(migrate_module.os, "rename", blocked)
    monkeypatch.setattr(migrate_module.time, "sleep", lambda _: None)
    first = await migrate(client, root)
    assert first["renamed_to"] is None and any(
        "could not be renamed" in p for p in first["problems"]
    )
    assert (root / ".organizer").is_dir()
    monkeypatch.undo()
    second = await migrate(client, root)
    assert second["status"] == "resumed" and second["renamed_to"].startswith(".organizer.migrated-")
    assert not (root / ".organizer").exists()


async def test_the_renamed_folder_name_never_collides(client: InProcessClient, root: Path) -> None:
    stamp_taken = root / ".organizer.migrated-20261205"
    stamp_taken.mkdir()
    result = await migrate(client, root)
    assert result["renamed_to"] == ".organizer.migrated-20261205-2" and stamp_taken.is_dir()


# -- what is refused -----------------------------------------------------------------------------


async def test_a_folder_without_1x_state_is_refused(
    client: InProcessClient, tmp_path: Path
) -> None:
    with pytest.raises(TctError) as caught:
        await migrate(client, tmp_path)
    assert caught.value.code == ErrorCode.invalid_argument
    with pytest.raises(TctError):
        await migrate(client, tmp_path / "absent")


async def test_a_2x_base_next_to_1x_state_is_not_overwritten(
    client: InProcessClient, root: Path
) -> None:
    (root / ".tct").mkdir()
    (root / ".tct/kb.toml").write_text(
        'schema = 1\nid = "01JXXXXXXXXXXXXXXXXXXXXXXX"\n', encoding="utf-8"
    )
    with pytest.raises(TctError) as caught:
        await migrate(client, root)
    assert (
        caught.value.code == ErrorCode.invalid_argument
        and "already holds a 2.x base" in caught.value.message
    )


async def test_opening_or_initialising_a_1x_folder_asks_for_the_migration(
    client: InProcessClient, root: Path
) -> None:
    for call, params in (("kb.open", {"path": str(root)}), ("kb.init", {"path": str(root)})):
        with pytest.raises(TctError) as caught:
            await client.call(call, params)
        assert caught.value.code == ErrorCode.migration_required
        assert caught.value.data == {"path": str(root)} and "tct migrate" in caught.value.hint
    with pytest.raises(TctError) as sub:  # a sub-folder of the 1.x folder asks too
        await client.call("kb.open", {"path": str(root / "COPIL")})
    assert sub.value.code == ErrorCode.migration_required
    await migrate(client, root)
    assert (await client.call("kb.open", {"path": str(root)}))["name"] == "copy of sirh"


async def test_the_1x_folders_are_never_scanned(client: InProcessClient, root: Path) -> None:
    await migrate(client, root)
    (root / ".organizer").mkdir()
    (root / ".organizer/stray.txt").write_text("1.x state", encoding="utf-8")
    kb_id = (await client.open_kb(root))["kb_id"]
    await scan_result(client, kb_id)
    paths = {
        i["path"] for i in (await client.call("doc.list", {"kb": kb_id, "limit": 500}))["items"]
    }
    assert not any(".organizer" in p for p in paths)


# -- paths and problems --------------------------------------------------------------------------


def write_1x(
    root: Path, files: dict[str, tuple[str, str | None]], target: str | None = None
) -> None:
    """A minimal 1.x folder. ``files`` maps a file's 1.x path to ``(relative path, text)``; a text
    of ``None`` means the file is not there any more."""
    (root / ".organizer").mkdir(parents=True)
    documents = {}
    for path, (relative, text) in files.items():
        checksum = hashlib.sha256((text or path).encode()).hexdigest()
        documents[checksum] = {"checksum": checksum, "path": path, "title": "T", "type": "memo",
                               "status": "active", "last_analyzed": "2026-01-02T03:04:05+00:00"}  # fmt: skip
        if text is not None:
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_text(text, encoding="utf-8")
    (root / ".organizer/registry.json").write_text(
        json.dumps({"documents": documents}), encoding="utf-8"
    )
    if target:
        (root / "manifest.json").write_text(json.dumps({"target": target}), encoding="utf-8")


async def test_windows_paths_are_rebased_without_a_manifest(
    client: InProcessClient, tmp_path: Path
) -> None:
    root = tmp_path / "Proj"
    write_1x(
        root,
        {
            "C:\\Users\\Me\\Proj\\a\\x.txt": ("a/x.txt", "x"),
            "C:\\Users\\Me\\Proj\\b\\y.txt": ("b/y.txt", "y"),
        },
    )
    result = await migrate(client, root)
    assert result["counts"]["documents"] == 2 and result["problems"] == []
    kb = base_of(client, (await client.open_kb(root))["kb_id"])
    assert [r["path"] for r in kb.state.query("SELECT path FROM documents ORDER BY path")] == [
        "a/x.txt",
        "b/y.txt",
    ]


async def test_a_record_whose_file_is_gone_is_kept_and_a_stranger_path_is_reported(
    client: InProcessClient, tmp_path: Path
) -> None:
    root = tmp_path / "Proj"
    write_1x(
        root,
        {
            "/h/me/Proj/a/x.txt": ("a/x.txt", "x"),
            "/h/me/Proj/a/gone.txt": ("a/gone.txt", None),
            "/elsewhere/z.txt": ("z.txt", "z"),
        },
        target="/h/me/Proj",
    )
    result = await migrate(client, root)
    assert result["counts"]["documents"] == 2 and result["counts"]["skipped"] == 1
    assert any("not below the base" in p for p in result["problems"])
    kb = base_of(client, (await client.open_kb(root))["kb_id"])
    sizes = {r["content_id"]: r["size"] for r in kb.state.query("SELECT * FROM contents")}
    assert sorted(sizes.values()) == [0, 1]  # the gone file has no size until a scan sees it
    await scan_result(client, kb.kb_id)
    assert (await client.call("kb.status", {"kb": kb.kb_id}))["files"]["missing"] == 1


async def test_the_home_is_not_touched(client: InProcessClient, root: Path, tmp_path: Path) -> None:
    await migrate(client, root)
    assert not (tmp_path / ".telcontar").exists()
