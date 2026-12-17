"""Stages 1 and 2 of the placement engine, then the run, the plan and the apply."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import placement
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.placement import Doc, match_rules, place
from telcontar.core.taxonomy import Taxonomy
from tests.support.plans import approve, apply_plan, preview, stored
from tests.support.scan import base_of, open_client, put, scan_result, start


def tax(*categories: dict[str, Any]) -> Taxonomy:
    return Taxonomy.model_validate(
        {"schema": 1, "version": 1, "status": "validated", "categories": list(categories)}
    )


def cat(cid: str, **extra: Any) -> dict[str, Any]:
    return {"id": cid, "name": cid.title(), "status": "validated", **extra}


def doc(doc_id: str, path: str, content: str = "", kind: str = "") -> Doc:
    return Doc(doc_id, path, content or f"c-{doc_id}", kind)


def test_a_rule_needs_every_key_and_the_deepest_match_wins() -> None:
    plan = tax(
        cat("admin", match={"extensions": ["PDF"]}),
        cat("bills", parent="admin", match={"extensions": [".pdf"], "names": ["Invoice*"]}),
        cat("empty", match={}),
    )
    found = match_rules(doc("A", "in/invoice-1.pdf"), plan)
    assert found and (found.category, found.confidence) == ("bills", placement.RULE_CONFIDENCE)
    other = match_rules(doc("B", "in/letter.pdf"), plan)
    assert other and other.category == "admin"
    assert match_rules(doc("C", "in/invoice-1.txt"), plan) is None


def test_rules_are_alternatives_words_are_contained_and_exceptions_redirect() -> None:
    plan = tax(
        cat(
            "bills",
            match=[{"types": ["invoice"]}, {"names": ["facture"]}],  # gate G4, R-07 and R-06
            unless=[
                {"when": "Copies for the bank", "to": "bank", "match": {"names": ["*banque*"]}}
            ],
        ),
        cat("bank"),
    )
    by_name = match_rules(doc("A", "inbox/g4-facture-1.txt"), plan)  # no type yet: OR, not AND
    assert by_name and by_name.category == "bills"
    by_type = match_rules(doc("B", "inbox/x.pdf", kind="invoice"), plan)
    assert by_type and by_type.category == "bills"
    elsewhere = match_rules(doc("C", "inbox/facture banque.pdf"), plan)
    assert elsewhere and elsewhere.category == "bank"
    assert match_rules(doc("D", "inbox/letter.pdf"), plan) is None


def test_two_branches_and_unvalidated_rules_are_not_sure() -> None:
    plan = tax(cat("a", match={"folders": ["in"]}), cat("b", match={"types": ["report"]}))
    both = match_rules(doc("A", "in/x.pdf", kind="Report"), plan)
    assert both and not both.decided and {c for c, _ in both.candidates} == {"a", "b"}
    guess = tax(cat("a", match={"folders": ["in"]}, status="proposed"))
    found = match_rules(doc("A", "in/x.pdf"), guess)
    assert found and found.decided and found.confidence == placement.PROPOSED_RULE_CONFIDENCE


def test_neighbours_copy_content_then_names_then_a_covered_folder() -> None:
    plan = tax(cat("a"), cat("b"))
    docs = [
        doc("S1", "a/report alpha 2024.txt", "same"),
        doc("S2", "kept/minutes board january.txt"),
        doc("S3", "kept/notes.txt"),
        doc("S4", "kept/todo.txt"),
        doc("T1", "in/copy.txt", "same"),
        doc("T2", "in/minutes board january 2.txt"),
        doc("T3", "kept/unrelated words.txt"),
        doc("T4", "in/zzz.txt"),
    ]
    seeds = {"S1": "a", "S2": "b", "S3": "b", "S4": "b"}
    found = {p.doc_id: p for p in place(docs, plan, seeds)}
    assert (found["T1"].category, found["T1"].confidence) == ("a", 0.97)
    assert found["T2"].category == "b" and found["T2"].decided
    assert found["T3"].category == "b" and found["T3"].confidence >= 0.9  # 3 of 4 files agree
    assert found["T4"].category is None and not found["T4"].decided
    assert "S1" not in found


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


BODY = {
    "categories": [
        {"id": "bills", "name": "Bills", "match": {"names": ["invoice*"]}},
        {"id": "trips", "name": "Trips", "match": {"names": ["ticket*"]}},
    ]
}


async def test_a_run_becomes_a_plan_that_files_the_documents(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    put(base, "in/invoice-1.txt", "one")
    put(base, "Bills/invoice-2.txt", "two")
    put(base, "in/ticket-1.txt", "three")
    put(base, "in/zzz.txt", "four")
    kb = await start(client, base)
    await scan_result(client, kb)
    with pytest.raises(TctError) as caught:
        await client.call("placement.suggest", {"kb": kb})
    assert caught.value.code == ErrorCode.invalid_argument  # no taxonomy yet
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": BODY})
    await client.call("taxonomy.save", {"kb": kb, "status": "validated"})

    job = await client.call("placement.suggest", {"kb": kb})
    done = (await client.job_wait(job["job_id"]))["result"]
    assert done["counts"] == {"documents": 4, "decided": 3, "rules": 3, "undecided": 1}
    page = await client.call("placement.page", {"kb": kb, "undecided_only": True})
    assert [row["path"] for row in page["rows"]] == ["in/zzz.txt"]

    made = await client.call("placement.plan", {"kb": kb, "rationale": "Bills with bills."})
    shown = await preview(client, kb, made["plan_id"])
    assert shown["ok"], shown["checks"]
    ops = [(c["op"], c["to"]) for c in shown["changes"]]
    assert ops.count(("move", "Bills/invoice-1.txt")) == 1
    assert [op for op, _ in ops].count("set_category") == 3  # the one in place is not moved
    assert [op for op, _ in ops].count("move") == 2
    assert (base / "in/invoice-1.txt").exists()  # a simulation moves nothing

    token = await approve(client, kb, made["plan_id"])
    assert (await apply_plan(client, kb, made["plan_id"], token))["state"] == "succeeded"
    assert (base / "Trips/ticket-1.txt").exists() and (base / "in/zzz.txt").exists()
    assert stored(client, kb, made["plan_id"]).placement_run == done["run_id"]
    records = dict(base_of(client, kb).records.live("placement"))
    assert {
        (r["category"], r["stage"], r["confidence"], r["status"]) for r in records.values()
    } == {
        ("bills", "rules", 0.95, "applied"),
        ("trips", "rules", 0.95, "applied"),
    }

    await scan_result(client, kb)
    with pytest.raises(TctError) as caught:  # nothing left to do
        job = await client.call("placement.suggest", {"kb": kb})
        await client.job_wait(job["job_id"])
        await client.call("placement.plan", {"kb": kb, "rationale": "again"})
    assert "nothing to do" in caught.value.message
