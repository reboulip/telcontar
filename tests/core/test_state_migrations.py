"""The schema of ``state.db``: versioning, transactional migrations, newer versions, the tables."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.jobs import Job, JobState
from telcontar.core.state import migrations
from telcontar.core.state.migrations import (
    LOCAL_TABLES,
    PROJECTION_TABLES,
    SCHEMA_VERSION,
    current_version,
    migrate,
    statements,
)

REAL_STEPS = migrations.MIGRATIONS
LATEST = len(REAL_STEPS)

ALL_TABLES = {
    "meta",
    "record_shards",
    *PROJECTION_TABLES,
    *LOCAL_TABLES,
    "search_fts",
    "search_row",
}


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(tmp_path / "state.db", isolation_level=None)
    connection.row_factory = sqlite3.Row
    yield connection
    connection.close()


def table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row["name"] for row in rows}


def test_a_fresh_database_gets_every_table_and_the_current_version(
    conn: sqlite3.Connection,
) -> None:
    assert current_version(conn) == 0
    assert migrate(conn) == SCHEMA_VERSION == LATEST
    assert current_version(conn) == SCHEMA_VERSION
    assert ALL_TABLES <= table_names(conn)
    assert conn.execute("SELECT COUNT(*) FROM search_fts").fetchone()[0] == 0


def test_migrating_again_changes_nothing(conn: sqlite3.Connection) -> None:
    migrate(conn)
    conn.execute("INSERT INTO meta(key, value) VALUES('kept', 'yes')")
    assert migrate(conn) == SCHEMA_VERSION
    assert conn.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0] == "yes"
    assert current_version(conn) == SCHEMA_VERSION


def test_a_newer_database_is_refused_and_left_alone(conn: sqlite3.Connection) -> None:
    migrate(conn)
    conn.execute("PRAGMA user_version = 99")
    with pytest.raises(TctError) as caught:
        migrate(conn)
    assert caught.value.code == ErrorCode.not_supported
    assert "99" in caught.value.message and caught.value.hint
    assert current_version(conn) == 99
    assert not conn.in_transaction


def test_a_failure_inside_step_one_leaves_version_zero_and_no_table(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = "CREATE TABLE first_table(x);\nCREATE TABLE second_table(;\n"
    monkeypatch.setattr(migrations, "MIGRATIONS", (broken,))
    with pytest.raises(sqlite3.OperationalError):
        migrate(conn)
    assert current_version(conn) == 0
    assert table_names(conn) == set()
    assert not conn.in_transaction


def test_each_step_is_its_own_transaction(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        migrations,
        "MIGRATIONS",
        (*REAL_STEPS, "CREATE TABLE added_later(x);"),
    )
    migrate(conn)
    assert current_version(conn) == LATEST + 1 and "added_later" in table_names(conn)


def test_an_upgrade_runs_only_the_missing_steps(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate(conn)
    conn.execute("INSERT INTO meta(key, value) VALUES('kept', 'yes')")
    steps = (*REAL_STEPS, "CREATE TABLE added_later(x);")
    monkeypatch.setattr(migrations, "MIGRATIONS", steps)
    assert migrate(conn) == LATEST + 1
    assert conn.execute("SELECT value FROM meta WHERE key = 'kept'").fetchone()[0] == "yes"
    assert "added_later" in table_names(conn)


def test_a_failure_in_a_later_step_keeps_the_earlier_steps(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate(conn)
    steps = (*REAL_STEPS, "CREATE TABLE half(x);\nCREATE TABLE broken(;\n")
    monkeypatch.setattr(migrations, "MIGRATIONS", steps)
    with pytest.raises(sqlite3.OperationalError):
        migrate(conn)
    assert current_version(conn) == LATEST
    assert "half" not in table_names(conn) and ALL_TABLES <= table_names(conn)


def test_a_process_that_loses_the_race_skips_the_step_the_winner_did(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    winner = sqlite3.connect(path, isolation_level=None, timeout=10)
    loser = sqlite3.connect(path, isolation_level=None, timeout=10, check_same_thread=False)
    outcome: list[object] = []
    try:
        winner.execute("BEGIN IMMEDIATE")
        for statement in statements(REAL_STEPS[0]):
            winner.execute(statement)
        winner.execute("PRAGMA user_version = 1")

        def lose() -> None:
            try:
                outcome.append(migrate(loser))
            except Exception as exc:  # the test asserts there is none
                outcome.append(exc)

        thread = threading.Thread(target=lose)
        thread.start()
        thread.join(0.2)  # the loser waits for the write lock, with version 0 in its head
        winner.execute("COMMIT")
        thread.join()  # `timeout` ends its wait; closing under a live thread crashes Windows
        assert outcome == [SCHEMA_VERSION]  # it ran step 2 only
        assert current_version(loser) == SCHEMA_VERSION
    finally:
        winner.close()
        loser.close()


def test_the_statement_splitter_keeps_quoted_semicolons_and_rejects_a_tail() -> None:
    script = "CREATE TABLE a(x TEXT DEFAULT 'a;b');\nINSERT INTO a VALUES('c');\n"
    assert list(statements(script)) == [
        "CREATE TABLE a(x TEXT DEFAULT 'a;b');",
        "INSERT INTO a VALUES('c');",
    ]
    with pytest.raises(ValueError, match="incomplete"):
        list(statements("CREATE TABLE a(x);\nCREATE TABLE b(x)"))


def test_the_full_text_table_folds_case_and_diacritics(conn: sqlite3.Connection) -> None:
    migrate(conn)
    conn.execute(
        "INSERT INTO search_fts(text, kind, ref, locator) VALUES(?, 'doc', 'd1', 'p1')",
        ("Le Compte-rendu de l'ÉTÉ",),
    )
    hit = conn.execute(
        "SELECT ref, locator FROM search_fts WHERE search_fts MATCH 'ete'"
    ).fetchall()
    assert [(row["ref"], row["locator"]) for row in hit] == [("d1", "p1")]


def test_the_jobs_table_holds_a_job_record_and_gives_it_back(conn: sqlite3.Connection) -> None:
    """AD6 stores ``Job.to_record()`` here: the columns must fit without a second migration."""
    migrate(conn)
    job = Job(
        job_id="01JJOB",
        kind="scan",
        kb="01JKB",
        params={"full": True},
        state=JobState.interrupted,
        done=3,
        total=9,
        result={"x": 1},
        error={"code": "internal", "message": "m", "hint": ""},
        checkpoint={"phase": "walk"},
        created_at="2026-12-05T09:00:00.000Z",
        started_at="2026-12-05T09:00:01.000Z",
        ended_at="2026-12-05T09:00:02.000Z",
    )
    record = job.to_record()
    conn.execute(
        "INSERT INTO jobs(job_id, kind, kb, state, done, total, params_json, checkpoint_json, "
        "result_json, error_json, created_at, started_at, ended_at) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            record["job_id"],
            record["kind"],
            record["kb"],
            record["state"],
            record["progress"]["done"],
            record["progress"]["total"],
            json.dumps(record["params"]),
            json.dumps(record["checkpoint"]),
            json.dumps(record["result"]),
            json.dumps(record["error"]),
            record["created_at"],
            record["started_at"],
            record["ended_at"],
        ),
    )
    row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job.job_id,)).fetchone()
    restored = Job.from_record(
        {
            "job_id": row["job_id"],
            "kind": row["kind"],
            "kb": row["kb"],
            "state": row["state"],
            "progress": {"done": row["done"], "total": row["total"]},
            "params": json.loads(row["params_json"]),
            "checkpoint": json.loads(row["checkpoint_json"]),
            "result": json.loads(row["result_json"]),
            "error": json.loads(row["error_json"]),
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
        }
    )
    assert restored == job


def test_the_local_tables_and_projection_tables_are_separate_sets() -> None:
    assert not set(LOCAL_TABLES) & set(PROJECTION_TABLES)
    assert set(LOCAL_TABLES) == {
        "jobs",
        "scan_work",
        "fingerprints",
        "fp_untrusted",
        "egress",
        "ledger",
        "worklist",
        "worklist_item",
        "offer",
        "placement_run",
        "placement_item",
    }


def test_foreign_keys_cascade_a_document_delete_to_its_versions(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON")
    migrate(conn)
    conn.execute(
        "INSERT INTO documents(doc_id, shard, path, content_id, last_change_kind) "
        "VALUES('d', 'docs/aa.jsonl', 'p', 'c', 'new')"
    )
    conn.execute("INSERT INTO doc_versions(doc_id, seq, content_id) VALUES('d', 0, 'old')")
    conn.execute("DELETE FROM documents WHERE doc_id = 'd'")
    assert conn.execute("SELECT COUNT(*) FROM doc_versions").fetchone()[0] == 0


def test_version_10_gives_back_the_offers_nobody_read(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(migrations, "MIGRATIONS", REAL_STEPS[:9])
    migrate(conn)
    conn.executemany(
        "INSERT INTO offer(doc_id, depth, text_hash, count, at) VALUES (?, 'L2', 'h', 2, 't')",
        [("READ",), ("BLOCKED",), ("SERVED",)],
    )
    conn.executemany(
        "INSERT INTO egress(at, actor, destination, doc_id, content_id, chars, decision) "
        "VALUES ('t', 'mcp:x', 'runtime_llm', ?, 'c', 1, ?)",
        [("READ", "allowed"), ("BLOCKED", "blocked")],
    )
    monkeypatch.setattr(migrations, "MIGRATIONS", REAL_STEPS)
    migrate(conn)
    assert [row["doc_id"] for row in conn.execute("SELECT doc_id FROM offer")] == ["READ"]


def test_version_11_numbers_the_notes(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(migrations, "MIGRATIONS", REAL_STEPS[:10])
    migrate(conn)
    conn.execute("INSERT INTO search_fts(text, kind, ref, locator) VALUES ('t', 'note', 'm', 's')")
    monkeypatch.setattr(migrations, "MIGRATIONS", REAL_STEPS)
    migrate(conn)
    assert [tuple(row) for row in conn.execute("SELECT kind, ref FROM search_row")] == [
        ("note", "m")
    ]
