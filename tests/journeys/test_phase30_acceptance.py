"""Phase 30 acceptance (ROADMAP AE8): the CLI end to end on the three S corpora, profiles v2, and
the 1.x migration.

* The CLI journeys drive the real Typer app on a copy of a synthetic corpus: ``init``, ``scan``,
  ``status``, a seeded mutation set, ``scan``, ``status``, ``show``, ``log``, ``rebuild --index``.
  Every ``--json`` output is checked against the schema of its core result, the file axis against
  the oracle of ``benchmarks/corpusgen/mutate.py``, and the human output against a golden file.
* The profile tests are the three acceptance criteria of ``specs/profiles.md``.
* The migration tests run the 1.x fixture through ``tct migrate`` and check the criteria of
  ``specs/migration-1x.md`` that are not already pinned by ``tests/core/test_commands_migrate.py``.

Goldens are Linux output: these journeys do not run on the Windows CI.
"""

from __future__ import annotations

import json
import shutil
from collections import Counter
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from click.testing import Result
from typer.testing import CliRunner

from benchmarks.corpusgen import mutate
from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.cli.commands import migrate as cli_migrate
from telcontar.cli.main import app
from telcontar.core.client import InProcessClient
from telcontar.core.commands import migrate as migrate_module
from telcontar.core.commands.diff import DiffResult
from telcontar.core.commands.stats import StatsResult
from telcontar.core.commands.status import KbStatus
from telcontar.core.documents import ContentRepository
from telcontar.core.profiles import convert_toml, dump_document, load_profile, parse_document
from telcontar.core.repository.kbtoml import update_kb_toml
from telcontar.core.repository.layout import Layout
from telcontar.core.safety.keystore import KeyStore
from tests.journeys.golden import check_golden, normalise
from tests.support.corpora import copy_corpus
from tests.support.documents import field
from tests.support.keyring import InMemoryKeyring
from tests.support.oracle import (
    assert_the_oracle_hides_no_document,
    clutter_never_shares_bytes,
    make_nothing_racy,
)
from tests.support.scan import base_of, open_client, scan_result, start

runner = CliRunner()
FIXTURE_1X = Path(__file__).resolve().parents[1] / "fixtures/organizer-1x/sirh-S"
PROFILES_1X = Path(__file__).resolve().parents[1] / "fixtures/profiles-1x"
CORPORA = ["sirh", "household", "labo"]


def tct(*args: str, code: int = 0) -> Result:
    result = runner.invoke(app, list(args))
    assert result.exit_code == code, result.output
    return result


def as_json(*args: str, code: int = 0) -> Any:
    return json.loads(tct(*args, "--json", code=code).stdout)


def valid(model: Any, payload: Any) -> None:
    """``payload`` validates against the JSON Schema of ``model`` and round-trips through it."""
    jsonschema.Draft202012Validator(model.model_json_schema()).validate(payload)
    assert model.model_validate(payload).model_dump(mode="json", by_alias=True) == payload


@pytest.fixture(autouse=True)
def plain_terminal(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A wide terminal (no cut cell) and no colour, so the human output is the same everywhere; no real keyring or
    1.x home can be reached by a migration."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cli_migrate, "legacy_1x_config_dir", lambda: tmp_path / "no-1x-home")
    monkeypatch.setattr(cli_migrate, "make_keystore", lambda: KeyStore(InMemoryKeyring()))


# -- the CLI on the three S corpora ---------------------------------------------------------------


@pytest.mark.parametrize("name", CORPORA)
def test_the_cli_journey_on_an_s_corpus(name: str, tmp_path: Path) -> None:
    source = ensure_corpus(name, "S")
    base = tmp_path / "base"
    truth = copy_corpus(source, base)
    clutter = clutter_never_shares_bytes(truth, base)
    serial = iter(range(1, 10**6))
    make_nothing_racy(base, serial)
    tracked = len(truth["documents"]) + len(truth["clutter"])
    kb = ["--kb", str(base)]

    assert as_json("init", str(base))["created"] is True
    first = as_json("scan", *kb)
    assert first["counts"]["new"] == tracked and first["errors"] == []

    # status after the first scan: everything is new, pre-qualified (L1), nothing stale or failed
    before = as_json("status", *kb)
    valid(KbStatus, before)
    assert before["documents"] == {"tracked": tracked, "live": tracked}
    assert before["files"]["new"] == tracked and before["knowledge"]["levels"]["L1"] == tracked
    assert before["knowledge"]["markers"] == {
        "stale": 0, "failed": 0, "excluded": 0, "quarantined": 0, "trashed": 0,
    }  # fmt: skip
    assert before["last_scan"]["counts"]["new"] == tracked and before["jobs"] == []

    # mutate, rescan, and read the file axis back through status and show
    expected = mutate.apply_mutations(base, source, 1, "default")
    make_nothing_racy(base, serial)
    states = assert_the_oracle_hides_no_document(expected, truth, clutter)
    as_json("scan", *kb)
    after = as_json("status", *kb)
    valid(KbStatus, after)
    wanted = Counter(entry["state"] for entry in states.values())
    wanted_duplicates = sum(1 for entry in states.values() if entry["duplicate"])
    for state in ("new", "modified", "moved", "missing"):
        assert after["files"][state] == wanted[state], state
    assert after["last_scan"]["scan_id"] != before["last_scan"]["scan_id"]
    changed = sorted(p for p, e in states.items() if e["state"] in ("moved", "modified", "missing"))
    for path in changed[:12]:  # a sample: the core journey of Phase 29 compares every path
        shown = as_json("show", str(base / path), *kb)
        assert shown["state"] == states[path]["state"], path
        assert shown["content_id"] == states[path]["content_id"], path
    duplicates = as_json("duplicates", *kb)  # the list agrees with the count of status
    assert duplicates["files"] == after["files"]["duplicate"] == wanted_duplicates
    assert sum(len(g["paths"]) for g in duplicates["groups"]) == duplicates["files"]
    for state in ("new", "modified", "moved"):  # the filter and the count agree
        filtered = as_json("status", "--state", state, *kb)
        assert filtered["documents"]["tracked"] == wanted[state]

    # the other commands keep their schema
    valid(StatsResult, as_json("stats", *kb))
    valid(DiffResult, as_json("diff", "2000-01-01", *kb))

    # the index is thrown away and comes back: the same status, byte for byte
    assert as_json("rebuild", "--index", *kb)["documents"] >= 0
    assert as_json("status", *kb) == after

    # the human output, against golden files
    pick = next(p for p in changed if states[p]["state"] == "moved")
    for label, args in (
        ("status", ["status", *kb]),
        ("log", ["log", "--oldest-first", *kb]),
        ("show", ["show", str(base / pick), *kb]),
    ):
        check_golden(f"{name}-S-{label}", normalise(tct(*args).stdout, base))


def test_status_json_has_no_absolute_path_and_is_deterministic(tmp_path: Path) -> None:
    base = tmp_path / "base"
    copy_corpus(ensure_corpus("labo", "S"), base)
    make_nothing_racy(base, iter(range(1, 10**6)))
    tct("init", str(base))
    tct("scan", "--kb", str(base))
    first = tct("status", "--kb", str(base), "--json").stdout
    assert str(base) not in first
    assert tct("status", "--kb", str(base), "--json").stdout == first


def test_filters_and_exit_codes(tmp_path: Path) -> None:
    base = tmp_path / "base"
    copy_corpus(ensure_corpus("labo", "S"), base)
    make_nothing_racy(base, iter(range(1, 10**6)))
    tct("init", str(base))
    tct("scan", "--kb", str(base))
    kb = ["--kb", str(base)]
    everything = as_json("status", *kb)["documents"]["tracked"]
    top = sorted(p.name for p in base.iterdir() if p.is_dir() and not p.name.startswith("."))
    parts = [as_json("status", "--path", folder, *kb)["documents"]["tracked"] for folder in top]
    loose = len([p for p in base.iterdir() if p.is_file()])
    assert sum(parts) + loose == everything
    one = as_json("status", "--path", str(base / top[0]), *kb)  # an absolute path works too
    assert one["filters"]["path"] == top[0] and one["documents"]["tracked"] == parts[0]
    both = as_json("status", "--state", "new", "--state", "duplicate", *kb)
    assert (
        both["documents"]["tracked"]
        >= as_json("status", "--state", "duplicate", *kb)["documents"]["tracked"]
    )
    assert as_json("status", "--type", "no-such-type", *kb)["documents"]["tracked"] == 0

    bad = as_json("status", "--state", "nonsense", *kb, code=2)
    assert bad["error"]["code"] == "invalid_argument" and "L0" in bad["error"]["hint"]
    tct("status", "--path", "/outside", *kb, code=2)
    assert tct("status", "--kb", str(tmp_path), code=1).exit_code == 1  # no base here


def test_a_1x_folder_gets_migration_required_with_exit_code_3(tmp_path: Path) -> None:
    folder = tmp_path / "sirh"
    shutil.copytree(FIXTURE_1X, folder)
    error = as_json("status", "--kb", str(folder), code=3)["error"]
    assert error["code"] == "migration_required" and error["data"] == {"path": str(folder)}


# -- profiles (specs/profiles.md acceptance 1-3) --------------------------------------------------


@pytest.fixture
async def client(tct_home: Path, no_platformdirs: list[str]) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.mark.parametrize("name", ["is_it_project", "personal_files", "research_papers"])
def test_profile_criterion_1_the_converted_profiles_validate_and_round_trip(name: str) -> None:
    text = convert_toml(PROFILES_1X / f"{name}.toml")
    parsed, body, _ = parse_document(text, name)
    again, again_body, _ = parse_document(dump_document(parsed, body), name)
    assert (again, again_body) == (parsed, body)
    builtin = load_profile(name)  # the shipped one agrees on what the 1.x file said
    assert builtin.document_type_ids() == tuple(t.id for t in parsed.document_types)
    assert set(builtin.required_fields()) == {n for n, f in parsed.fields.items() if f.required}


async def put(client: InProcessClient, kb: str, path: str, name: str, value: Any) -> None:
    handle = base_of(client, kb)
    cid = handle.state.query("SELECT content_id FROM documents WHERE path = ?", (path,))[0][0]
    with handle.records.batch():
        ContentRepository(handle.records, clock=handle.clock).set_field(
            cid, name, field(value, "human", content=cid, profile_version=1)
        )
    handle.state.catch_up()


async def reopen(client: InProcessClient, root: Path) -> str:
    """Close and open the base again, so a changed ``kb.toml`` or profile file is read."""
    kb = (await client.open_kb(root))["kb_id"]
    await client.call("kb.close", {"kb": kb})
    return str((await client.open_kb(root))["kb_id"])


async def test_profile_criterion_2_a_base_extending_a_builtin_validates_both_sets_of_types(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    copy_corpus(ensure_corpus("sirh", "S"), base)
    kb = await start(client, base)
    await scan_result(client, kb)
    layout = Layout(base)
    layout.profile_md.write_text(
        "---\nschema: 1\nid: mine\nversion: 1\nextends: is_it_project\n"
        "document_types:\n  - { id: steering_minutes, label: { fr: Compte rendu de COPIL } }\n---\n",
        encoding="utf-8",
    )
    update_kb_toml(layout.kb_toml, {"profile": "local"})
    kb = await reopen(client, base)
    paths = [
        r["path"] for r in base_of(client, kb).state.query("SELECT path FROM documents LIMIT 3")
    ]
    for path, kind in zip(paths, ["support_copil", "steering_minutes", "novel"], strict=True):
        await put(client, kb, path, "type", kind)
    for kind, count in (("support_copil", 1), ("steering_minutes", 1), ("novel", 1)):
        status = await client.call("kb.status", {"kb": kb, "type": kind})
        assert status["documents"]["tracked"] == count, kind
    stale = await client.call("kb.status", {"kb": kb, "state": ["stale"]})
    assert stale["documents"]["tracked"] == 1  # only the type the merged profile does not list
    shown = await client.call("doc.get", {"kb": kb, "doc": paths[2]})
    assert shown["fields"]["type"]["stale"] == ["profile_mismatch"]
    for good in paths[:2]:
        assert (await client.call("doc.get", {"kb": kb, "doc": good}))["fields"]["type"][
            "stale"
        ] == []


async def test_profile_criterion_3_editing_a_field_definition_marks_exactly_its_values_stale(
    client: InProcessClient, tmp_path: Path
) -> None:
    root = tmp_path / "sirh"
    shutil.copytree(FIXTURE_1X, root)
    await client.call("kb.migrate", {"path": str(root)})  # the values rest on field version 1
    kb = str((await client.open_kb(root))["kb_id"])
    before = await client.call("kb.status", {"kb": kb})
    assert before["knowledge"]["markers"]["stale"] == 0
    registry = json.loads(
        (next(root.glob(".organizer.migrated-*")) / "registry.json").read_text(encoding="utf-8")
    )
    with_summary = sum(1 for d in registry["documents"].values() if d["summary"])

    Layout(root).profile_md.write_text(
        "---\nschema: 1\nid: mine\nversion: 2\nextends: is_it_project\n"
        "fields:\n  summary: { version: 2 }\n---\n",
        encoding="utf-8",
    )
    update_kb_toml(Layout(root).kb_toml, {"profile": "local"})
    kb = await reopen(client, root)
    after = await client.call("kb.status", {"kb": kb})
    assert after["knowledge"]["markers"]["stale"] == with_summary
    listed = await client.call("doc.list", {"kb": kb, "limit": 500})
    shown = await client.call("doc.get", {"kb": kb, "doc": listed["items"][0]["doc_id"]})
    flagged = {n for n, f in shown["fields"].items() if f["stale"]}
    assert flagged <= {"summary"}  # no other field is marked
    assert all(f["stale"] == ["profile"] for n, f in shown["fields"].items() if n in flagged)
    assert "title" in shown["fields"] and shown["fields"]["title"]["stale"] == []


# -- the migration through the CLI ----------------------------------------------------------------


def test_the_cli_migration_matches_the_core_one_after_an_interruption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clean, crashed = tmp_path / "clean", tmp_path / "crashed"
    shutil.copytree(FIXTURE_1X, clean)
    shutil.copytree(FIXTURE_1X, crashed)
    done = as_json("migrate", str(clean))
    assert done["status"] == "migrated" and done["scan"]["new"] == 24

    class Interrupted(BaseException):
        pass

    def stop(step: str) -> None:
        if step == "logs":
            raise Interrupted(step)

    with monkeypatch.context() as hook:  # undo only the hook, never the isolation fixtures
        hook.setattr(migrate_module, "_after_step", stop)
        with pytest.raises(Interrupted):
            runner.invoke(app, ["migrate", str(crashed), "--json"], catch_exceptions=False)
    resumed = as_json("migrate", str(crashed))
    assert resumed["status"] == "resumed" and resumed["counts"] == done["counts"]

    def comparable(root: Path) -> dict[str, Any]:
        status = as_json("status", "--kb", str(root))
        status["kb"] = status["last_scan"] = None  # ids and times differ between two bases
        return status

    assert comparable(clean) == comparable(crashed)
    assert as_json("migrate", str(crashed))["status"] == "nothing_to_do"


async def test_a_migrated_base_shows_no_new_document_that_1x_knew(
    client: InProcessClient, tmp_path: Path
) -> None:
    root = tmp_path / "sirh"
    shutil.copytree(FIXTURE_1X, root)
    registry = json.loads((root / ".organizer/registry.json").read_text(encoding="utf-8"))
    known = {
        Path(d["path"]).relative_to("/home/demo/Projet SIRH").as_posix()
        for d in registry["documents"].values()
    }
    await client.call("kb.migrate", {"path": str(root)})
    kb = str((await client.open_kb(root))["kb_id"])
    await scan_result(client, kb)
    new = (await client.call("doc.list", {"kb": kb, "limit": 500, "state": ["new"]}))["items"]
    assert new and not ({item["path"] for item in new} & known)
    everything = (await client.call("doc.list", {"kb": kb, "limit": 500}))["items"]
    assert not [i["path"] for i in everything if i["path"].startswith(".organizer")]
