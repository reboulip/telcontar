"""``plan.create``, ``plan.add_ops`` and ``plan.preview``: build a plan, see what it would do."""

from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import commands
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from tests.support.plans import doc_id, make_plan, preview, stored
from tests.support.scan import base_of, build_tree, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    """A scanned base: docs/file-{0,2,4,6}.txt and notes/file-{1,3,5,7}.txt."""
    base = tmp_path / "base"
    build_tree(base, 8)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


def codes(result: dict[str, Any], level: str | None = None) -> list[str]:
    return [c["code"] for c in result["checks"] if level in (None, c["level"])]


def test_the_plan_commands_are_registered_write_commands() -> None:
    commands.discover()
    for name in ("plan.create", "plan.add_ops", "plan.preview"):
        command = commands.get(name)
        assert command is not None and not command.read_only and command.summary


async def test_a_plan_is_created_filled_and_previewed(client: InProcessClient, kb: str) -> None:
    created = await client.call("plan.create", {"kb": kb, "title": "tidy"})
    assert created["state"] == "draft" and created["revision"] == 1 and created["op_count"] == 0
    plan_id = created["plan_id"]
    added = await client.call(
        "plan.add_ops", {"kb": kb, "plan_id": plan_id, "ops": [{"op": "mkdir", "path": "Archive"}]}
    )
    assert added["revision"] == 2 and added["op_count"] == 1
    shown = await preview(client, kb, plan_id)
    assert shown["state"] == "previewed" and shown["ok"] and shown["confirm_token"]
    assert shown["counts"]["ops"] == {"mkdir": 1}
    change = shown["changes"][0]
    assert (change["seq"], change["op"], change["outcome"], change["to"]) == (
        0,
        "mkdir",
        "ok",
        "Archive",
    )
    again = await preview(client, kb, plan_id)
    assert again["confirm_token"] == shown["confirm_token"]  # same revision, same token
    await client.call(
        "plan.add_ops", {"kb": kb, "plan_id": plan_id, "ops": [{"op": "mkdir", "path": "Other"}]}
    )
    changed = await preview(client, kb, plan_id)
    assert changed["revision"] == 3 and changed["confirm_token"] != shown["confirm_token"]


async def test_previewing_changes_no_file_and_no_record(client: InProcessClient, kb: str) -> None:
    base = base_of(client, kb).root
    before = sorted(
        p.relative_to(base).as_posix() for p in base.rglob("*") if ".tct" not in p.parts
    )
    d = await doc_id(client, kb, "docs/file-0.txt")
    plan_id = await make_plan(
        client,
        kb,
        [
            {"op": "move", "doc": d, "dest_dir": "Archive"},
            {"op": "trash", "path": "notes/file-1.txt"},
            {"op": "write_file", "path": "README.md", "content": "hello"},
        ],
    )
    await preview(client, kb, plan_id)
    after = sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if ".tct" not in p.parts)
    assert after == before
    assert (await client.call("kb.status", {"kb": kb}))["documents"]["tracked"] == 8


async def test_unknown_and_malformed_plan_ids_are_plan_not_found(
    client: InProcessClient, kb: str
) -> None:
    for plan_id in ("01M96N8W0YR1XRKQZTJPX9A535", "../../etc/passwd"):
        with pytest.raises(TctError) as caught:
            await preview(client, kb, plan_id)
        assert caught.value.code == ErrorCode.plan_not_found


async def test_add_ops_rejects_the_whole_batch_and_names_each_bad_op(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(client, kb, [{"op": "mkdir", "path": "ok"}])
    with pytest.raises(TctError) as caught:
        await client.call(
            "plan.add_ops",
            {
                "kb": kb,
                "plan_id": plan_id,
                "ops": [
                    {"op": "mkdir", "path": "fine"},
                    {"op": "move", "path": "docs/file-0.txt", "dest_dir": "../outside"},
                    {"op": "rename", "path": "docs/file-0.txt", "new_name": "a/b"},
                    {"op": "write_file", "path": ".tct/kb.toml", "content": "x"},
                ],
            },
        )
    assert caught.value.code == ErrorCode.invalid_argument
    assert [e["index"] for e in caught.value.data["errors"]] == [1, 2, 3]
    assert caught.value.data["errors"][0]["code"] == ErrorCode.path_outside_base
    assert stored(client, kb, plan_id).revision == 2  # nothing of the bad batch was added


async def test_add_ops_may_write_notes_but_nothing_else_under_tct(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(
        client, kb, [{"op": "write_file", "path": ".tct/notes/2026-12-06-x.md", "content": "n"}]
    )
    shown = await preview(client, kb, plan_id)
    assert shown["ok"] and shown["changes"][0]["to"] == ".tct/notes/2026-12-06-x.md"
    assert shown["changes"][0]["bytes"] == 1


async def test_a_collision_gets_a_suffix_skips_or_fails_as_asked(
    client: InProcessClient, kb: str
) -> None:
    base = base_of(client, kb).root
    put(base, "Archive/file-0.txt", "someone else")
    d0 = await doc_id(client, kb, "docs/file-0.txt")
    d2 = await doc_id(client, kb, "docs/file-2.txt")
    put(base, "Archive/file-2.txt", "again")
    d4 = await doc_id(client, kb, "docs/file-4.txt")
    put(base, "Archive/file-4.txt", "and again")
    plan_id = await make_plan(
        client,
        kb,
        [
            {"op": "move", "doc": d0, "dest_dir": "Archive"},
            {"op": "move", "doc": d2, "dest_dir": "Archive", "on_collision": "skip"},
            {"op": "move", "doc": d4, "dest_dir": "Archive", "on_collision": "fail"},
        ],
    )
    shown = await preview(client, kb, plan_id)
    assert [(c["outcome"], c.get("to")) for c in shown["changes"]] == [
        ("suffixed", "Archive/file-0 (2).txt"),
        ("skipped", "Archive/file-2.txt"),
        ("failed", "Archive/file-4.txt"),
    ]
    assert not shown["ok"]
    assert codes(shown, "warning") == ["name_collision"] * 2
    assert codes(shown, "error") == ["name_collision"]
    assert shown["counts"]["suffixed"] == 1 and shown["counts"]["skipped"] == 1


async def test_two_moves_to_one_name_in_one_plan_do_not_overwrite_each_other(
    client: InProcessClient, kb: str
) -> None:
    base = base_of(client, kb).root
    put(base, "notes/file-0.txt", "same name as docs/file-0.txt")
    await scan_result(client, kb)
    a = await doc_id(client, kb, "docs/file-0.txt")
    b = await doc_id(client, kb, "notes/file-0.txt")
    plan_id = await make_plan(
        client,
        kb,
        [{"op": "move", "doc": a, "dest_dir": "Out"}, {"op": "move", "doc": b, "dest_dir": "Out"}],
    )
    shown = await preview(client, kb, plan_id)
    assert [c["to"] for c in shown["changes"]] == ["Out/file-0.txt", "Out/file-0 (2).txt"]


async def test_a_path_names_the_tree_after_the_earlier_operations(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(
        client,
        kb,
        [
            {"op": "rename", "path": "docs/file-0.txt", "new_name": "first.txt"},
            {"op": "move", "path": "docs/first.txt", "dest_dir": "Out"},
            {"op": "trash", "path": "docs/file-0.txt"},  # the old name is gone by now
        ],
    )
    shown = await preview(client, kb, plan_id)
    assert [c["outcome"] for c in shown["changes"]] == ["ok", "ok", "failed"]
    assert shown["changes"][1]["from"] == "docs/first.txt"
    assert codes(shown, "error") == ["source_missing"]


async def test_a_case_only_rename_does_not_collide_with_itself(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(
        client, kb, [{"op": "rename", "path": "docs/file-0.txt", "new_name": "FILE-0.txt"}]
    )
    shown = await preview(client, kb, plan_id)
    assert shown["ok"] and shown["changes"][0]["outcome"] == "ok" and not shown["checks"]


async def test_a_folder_moves_with_its_documents_and_an_emptied_folder_is_reported(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(
        client,
        kb,
        [
            {"op": "move", "path": "docs", "dest_dir": "Archive"},
            {"op": "trash", "path": "notes/file-1.txt"},
        ],
    )
    shown = await preview(client, kb, plan_id)
    assert shown["changes"][0]["docs"] == 4 and shown["changes"][0]["to"] == "Archive/docs"
    emptied = [c["path"] for c in shown["checks"] if c["code"] == "emptied_folder"]
    assert emptied == []  # notes still holds three documents, docs moved as a whole
    last = await make_plan(
        client, kb, [{"op": "trash", "path": f"docs/file-{n}.txt"} for n in (0, 2, 4, 6)]
    )
    shown = await preview(client, kb, last)
    assert [c["path"] for c in shown["checks"] if c["code"] == "emptied_folder"] == ["docs"]
    assert shown["ok"]  # a warning, not an error


async def test_a_folder_cannot_move_into_itself(client: InProcessClient, kb: str) -> None:
    plan_id = await make_plan(client, kb, [{"op": "move", "path": "docs", "dest_dir": "docs/sub"}])
    shown = await preview(client, kb, plan_id)
    assert shown["changes"][0]["outcome"] == "failed" and codes(shown, "error") == [
        "invalid_target"
    ]


async def test_trash_shows_its_destination_in_the_plans_batch(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(
        client, kb, [{"op": "trash", "path": "docs/file-0.txt", "reason": "dup"}]
    )
    shown = await preview(client, kb, plan_id)
    assert shown["changes"][0]["to"] == f".tct/bin/{plan_id}/docs/file-0.txt"
    assert shown["changes"][0]["reason"] == "dup"


async def test_quarantined_and_excluded_documents_are_marked(
    client: InProcessClient, kb: str
) -> None:
    from telcontar.core.documents import DocumentRepository

    handle = base_of(client, kb)
    d = await doc_id(client, kb, "docs/file-0.txt")
    docs = DocumentRepository(handle.records, clock=client.engine.clock)
    docs.set_marker(d, "quarantined", True)
    handle.records.sync()
    handle.state.catch_up()
    plan_id = await make_plan(
        client,
        kb,
        [
            {"op": "move", "doc": d, "dest_dir": "Out"},
            {"op": "quarantine", "doc": d, "reason": "x"},
        ],
    )
    shown = await preview(client, kb, plan_id)
    assert codes(shown) == ["marked_document"]
    assert [c["outcome"] for c in shown["changes"]] == ["ok", "skipped"]


async def test_an_unknown_document_is_a_source_missing_error(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(client, kb, [{"op": "trash", "doc": "01M96N8W0YR1XRKQZTJPX9A535"}])
    shown = await preview(client, kb, plan_id)
    assert not shown["ok"] and codes(shown) == ["source_missing"]


async def test_write_file_never_overwrites(client: InProcessClient, kb: str) -> None:
    plan_id = await make_plan(
        client,
        kb,
        [
            {"op": "write_file", "path": "docs/file-0.txt", "content": "x"},
            {"op": "write_file", "path": "New/a.md", "content": "x"},
            {"op": "write_file", "path": "New/A.md", "content": "y"},
        ],
    )
    shown = await preview(client, kb, plan_id)
    assert [c["outcome"] for c in shown["changes"]] == ["failed", "ok", "failed"]
    assert codes(shown, "error") == ["name_collision", "name_collision"]


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("CON.txt", "reserved_name"),
        ("nul.pdf", "reserved_name"),
        ("LPT1.docx", "reserved_name"),
        ("report: v2.xlsx", "forbidden_character"),
        ('say "final".docx', "forbidden_character"),
        ("<draft>.txt", "forbidden_character"),
        ("a|b.md", "forbidden_character"),
        ("a*.pdf", "forbidden_character"),
        ("a?.docx", "forbidden_character"),
        ("trailing.pdf ", "trailing_dot_or_space"),
        ("dot.", "trailing_dot_or_space"),
    ],
)
async def test_names_that_break_windows_are_errors_on_every_os(
    client: InProcessClient, kb: str, name: str, code: str
) -> None:
    if sys.platform == "win32":
        pytest.skip("confine refuses these names at add_ops time on Windows")
    plan_id = await make_plan(
        client, kb, [{"op": "rename", "path": "docs/file-0.txt", "new_name": name}]
    )
    shown = await preview(client, kb, plan_id)
    assert not shown["ok"] and codes(shown, "error") == [code]


async def test_a_reserved_folder_name_in_a_destination_is_caught(
    client: InProcessClient, kb: str
) -> None:
    plan_id = await make_plan(
        client, kb, [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "AUX/x"}]
    )
    shown = await preview(client, kb, plan_id)
    assert codes(shown, "error") == ["reserved_name"]


async def test_long_paths_are_warnings_with_both_limits(client: InProcessClient, kb: str) -> None:
    deep = "/".join(["section"] * 55)  # 439 characters
    plan_id = await make_plan(
        client, kb, [{"op": "move", "path": "docs/file-0.txt", "dest_dir": deep}]
    )
    shown = await preview(client, kb, plan_id)
    assert shown["ok"] and set(codes(shown, "warning")) == {
        "path_too_long",
        "path_too_long_sharepoint",
    }
    mid = "/".join(["section"] * 33)  # 260 to 400 characters in the base
    plan_id = await make_plan(
        client, kb, [{"op": "move", "path": "docs/file-2.txt", "dest_dir": mid}]
    )
    assert "path_too_long_sharepoint" not in codes(await preview(client, kb, plan_id))


async def test_the_preview_is_capped_at_limit(client: InProcessClient, kb: str) -> None:
    plan_id = await make_plan(client, kb, [{"op": "mkdir", "path": f"d{n}"} for n in range(30)])
    shown = await preview(client, kb, plan_id, limit=10)
    assert len(shown["changes"]) == 10 and shown["truncated"]
    assert shown["counts"]["ops"] == {"mkdir": 30}


async def test_a_plan_that_was_applied_cannot_get_more_ops(
    client: InProcessClient, kb: str
) -> None:
    from telcontar.core.plans.model import PlanState, PlanStore

    plan_id = await make_plan(client, kb, [{"op": "mkdir", "path": "x"}])
    handle = base_of(client, kb)
    store = PlanStore(handle.layout)
    plan = store.get(plan_id)
    plan.state = PlanState.applied
    store.save(plan)
    with pytest.raises(TctError) as caught:
        await client.call(
            "plan.add_ops", {"kb": kb, "plan_id": plan_id, "ops": [{"op": "mkdir", "path": "y"}]}
        )
    assert caught.value.code == ErrorCode.plan_already_applied


async def test_a_read_only_base_refuses_to_create_a_plan(
    client: InProcessClient, kb: str, tmp_path: Path
) -> None:
    handle = base_of(client, kb)
    handle.read_only_reason = "test"
    with pytest.raises(TctError) as caught:
        await client.call("plan.create", {"kb": kb, "title": "x"})
    assert caught.value.code == ErrorCode.kb_read_only


@pytest.mark.skipif(sys.platform == "win32", reason="confine refuses these names on Windows")
async def test_the_preview_finds_what_the_corpus_ground_truth_says_it_must(
    client: InProcessClient, tmp_path: Path
) -> None:
    from benchmarks.corpusgen.cache import ensure_corpus, load_ground_truth
    from tests.support.corpora import copy_corpus

    source = ensure_corpus("sirh", "S")
    base = tmp_path / "sirh"
    copy_corpus(source, base)
    cases = load_ground_truth(source)["plan_check_cases"]
    kb = await start(client, base)
    await scan_result(client, kb)
    for case in cases:
        plan_id = await make_plan(
            client, kb, [{"op": "write_file", "path": case["target"], "content": "x"}]
        )
        shown = await preview(client, kb, plan_id)
        found = set(codes(shown))
        assert set(case["violations"]) <= found, (case["target"], found)
        errors = set(codes(shown, "error"))
        assert errors == {
            c for c in case["violations"] if c not in ("path_too_long", "path_too_long_sharepoint")
        }, case


async def test_the_rationale_is_stored_shown_and_optional(client: InProcessClient, kb: str) -> None:
    plain = await client.call("plan.create", {"kb": kb, "title": "tidy"})
    assert stored(client, kb, plain["plan_id"]).rationale == ""
    created = await client.call(
        "plan.create", {"kb": kb, "title": "tidy", "rationale": "Group the invoices by year."}
    )
    await client.call(
        "plan.add_ops",
        {"kb": kb, "plan_id": created["plan_id"], "ops": [{"op": "mkdir", "path": "Archive"}]},
    )
    shown = await preview(client, kb, created["plan_id"])
    assert shown["title"] == "tidy" and shown["rationale"] == "Group the invoices by year."
    assert shown["counts"]["by_code"] == {}
    with pytest.raises(TctError):
        await client.call("plan.create", {"kb": kb, "title": "t", "rationale": "x" * 501})


def test_a_plan_file_written_before_the_rationale_still_loads() -> None:
    from telcontar.core.plans.model import Plan

    old = {"plan_id": "P", "title": "t", "created_at": "z", "created_by": "cli", "updated_at": "z"}
    assert Plan.model_validate(old).rationale == ""
