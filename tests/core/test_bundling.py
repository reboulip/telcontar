from pathlib import Path
from typing import Any

import pytest

from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core import bundling
from telcontar.core.client import InProcessClient
from tests.support.corpora import copy_corpus
from tests.support.scan import base_of, open_client, put, scan_result, start

TEXT = " ".join(f"word{i}" for i in range(300))


def test_names_say_versions_and_copies() -> None:
    same = ["a/Plan v1.docx", "b/Plan_v2.docx", "c/Copie de Plan.docx", "d/Plan (2).docx"]
    assert {bundling.family_key(p) for p in same} == {"plan"}
    assert bundling.version_hint("b/Plan_v2.docx") == "v2"
    docs = [bundling.Doc(str(i), f"in/invoice-{i}.txt", str(i)) for i in range(3)]
    assert not bundling.name_pairs(docs)  # a numbered series is not versions of one document
    dated = [bundling.Doc(str(i), f"m/CR 2026-03-{i:02}.txt", str(i)) for i in range(1, 20)]
    assert not bundling.name_pairs(dated)  # nor are dated minutes


def test_near_copies_are_found_and_others_are_not() -> None:
    signatures = {
        "a": bundling.signature(TEXT),
        "b": bundling.signature(TEXT + " and one more sentence at the end"),
        "c": bundling.signature(" ".join(f"other{i}" for i in range(300))),
    }
    assert list(bundling.near_pairs(signatures, [])) == [("a", "b")]
    assert bundling.signature("  ") is None


def test_a_group_never_passes_its_cap() -> None:
    pairs = {
        (f"{i:03}", f"{i + 1:03}"): bundling.Pair(f"{i:03}", f"{i + 1:03}", exact=True)
        for i in range(99)
    }
    found = bundling.groups(pairs, [])
    assert max(len(group.docs) for group in found) == bundling.GROUP_DOCS


@pytest.fixture
async def client(tct_home: Path):
    async with open_client(tct_home) as instance:
        yield instance


async def test_a_run_groups_copies_and_versions(client: InProcessClient, tmp_path: Path) -> None:
    base = tmp_path / "base"
    put(base, "a/report v1.txt", TEXT)
    put(base, "b/report v2.txt", TEXT + " with an added conclusion")
    put(base, "c/same.txt", "exactly the same words here")
    put(base, "d/same again.txt", "exactly the same words here")
    put(base, "e/alone.txt", "nothing like the others at all")
    kb = await start(client, base)
    await scan_result(client, kb)
    job = await client.call("bundle.candidates", {"kb": kb})
    done = await client.job_wait(job["job_id"])
    assert done["state"] == "succeeded", done
    page = await client.call("bundle.page", {"kb": kb})
    found = {tuple(sorted(d["path"] for d in group["docs"])): group for group in page["groups"]}
    assert set(found) == {
        ("a/report v1.txt", "b/report v2.txt"),
        ("c/same.txt", "d/same again.txt"),
    }
    versions = found[("a/report v1.txt", "b/report v2.txt")]
    assert versions["signals"] == ["name", "near"]
    assert "exact" in found[("c/same.txt", "d/same again.txt")]["signals"]
    assert page["total"] == 2 and page["run_id"] == done["result"]["run_id"]
    one = await client.call("bundle.page", {"kb": kb, "offset": 1, "limit": 1})
    assert [g["seq"] for g in one["groups"]] == [1]


async def test_every_planted_pair_of_sirh_is_a_candidate(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "sirh"
    truth = copy_corpus(ensure_corpus("sirh", "S"), base)
    kb = await start(client, base)
    await scan_result(client, kb)
    job = await client.call("bundle.candidates", {"kb": kb})
    done = await client.job_wait(job["job_id"])
    assert done["state"] == "succeeded", done
    page = await client.call("bundle.page", {"kb": kb, "limit": 500})
    paths = {d["doc_id"]: d["path"] for group in page["groups"] for d in group["docs"]}
    together = [{d["path"] for d in group["docs"]} for group in page["groups"]]
    exact = {
        frozenset((paths[p["a"]], paths[p["b"]]))
        for group in page["groups"]
        for p in group["pairs"]
        if p["exact"]
    }
    missed = []
    for relation in truth["relations"]:
        kind, path_a, path_b = relation["kind"], relation["from"], relation["to"]
        if kind not in ("duplicate_of", "near_duplicate_of", "version_of"):
            continue
        if not any({path_a, path_b} <= group for group in together):
            missed.append((kind, path_a, path_b))
    assert not missed, missed
    assert exact  # exact copies carry the exact signal, which no model has to judge


async def test_groups_of_statements_to_compare_come_after_groups_of_documents(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    put(base, "x/first.txt", "something said about the budget")
    put(base, "y/second.txt", "a wholly different note on another day")
    put(base, "z/plan v1.txt", "one plan")
    put(base, "z/plan v2.txt", "quite another text")
    kb = await start(client, base)
    await scan_result(client, kb)
    records = base_of(client, kb).records
    docs = (await client.call("doc.list", {"kb": kb}))["items"]
    for doc in docs:
        if doc["path"].startswith(("x/", "y/")):
            records.upsert(
                "ku",
                doc["doc_id"],
                {"type": "decision", "statement": doc["path"], "about": ["c1"],
                 "provenance": {"fragment": f"{doc['content_id']}#0"}},
            )  # fmt: skip
    job = await client.call("bundle.candidates", {"kb": kb})
    await client.job_wait(job["job_id"])
    groups = (await client.call("bundle.page", {"kb": kb}))["groups"]
    assert [g["signals"] == ["ku_pairs"] for g in groups] == [False, True]


def test_the_closest_statements_of_a_crowded_concept_are_listed(tmp_path: Path) -> None:
    class Records:
        def __init__(self, units: dict[str, dict[str, Any]]) -> None:
            self.units = units

        def live(self, kind: str) -> list[tuple[str, dict[str, Any]]]:
            return sorted(self.units.items()) if kind == "ku" else []

        def get(self, kind: str, record_id: str) -> None:
            return None

    def unit(number: int, statement: str) -> dict[str, Any]:
        return {"type": "decision", "statement": statement, "about": ["c"],
                "provenance": {"fragment": f"sha256:{number}#0"}}  # fmt: skip

    units = {f"K{n:02}": unit(n, f"{n} " + "other words " * n) for n in range(20)}
    units["Y1"] = unit(91, "the support lasts 2 weeks")
    units["Y2"] = unit(92, "the support lasts 8 weeks")
    docs = [bundling.Doc(f"D{n}", f"{n}.txt", f"sha256:{n}") for n in (*range(20), 91, 92)]
    listed = bundling.ku_pairs(Records(units), docs, [])  # type: ignore[arg-type]
    assert ("Y1", "Y2") in [pair for found in listed.values() for pair in found]
