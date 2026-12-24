"""The taxonomy: versions, who may validate, placements, gaps and the link with plans."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.core import placements, taxonomy
from telcontar.core.client import InProcessClient
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.placements import Placement
from tests.support.plans import approved_and_applied, doc_id, make_plan, preview
from tests.support.scan import base_of, build_tree, open_client, scan_result, start


def category(cid: str, **extra: Any) -> dict[str, Any]:
    return {"id": cid, "name": cid, **extra}


BODY = {"categories": [category("docs"), category("notes"), category("sub", parent="docs")]}


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


@pytest.fixture
async def kb(client: InProcessClient, tmp_path: Path) -> str:
    """A scanned base: docs/file-{0,2}.txt and notes/file-{1,3}.txt."""
    base = tmp_path / "base"
    build_tree(base, 4)
    kb_id = await start(client, base)
    await scan_result(client, kb_id)
    return kb_id


async def save(client: InProcessClient, kb: str, **params: Any) -> dict[str, Any]:
    return await client.call("taxonomy.save", {"kb": kb, **params})


async def test_a_draft_is_rewritten_and_a_validated_version_gets_a_successor(
    client: InProcessClient, kb: str
) -> None:
    empty = await client.call("kb.taxonomy", {"kb": kb})
    assert empty["version"] == 0 and empty["taxonomy"] is None
    first = await save(client, kb, taxonomy=BODY)
    assert (first["version"], first["status"], first["created"]) == (1, "draft", True)
    again = await save(client, kb, taxonomy=BODY)
    assert again["version"] == 1 and not again["changed"]
    edited = {"categories": [*BODY["categories"], category("misc")]}
    assert (await save(client, kb, version=1, taxonomy=edited))["version"] == 1

    validated = await save(client, kb, status="validated")
    assert validated["status"] == "validated" and not validated["created"]
    successor = await save(client, kb, taxonomy=BODY)
    assert (successor["version"], successor["status"]) == (2, "draft")

    shown = await client.call("kb.taxonomy", {"kb": kb})
    assert [v["status"] for v in shown["versions"]] == ["validated", "draft"]
    assert shown["target_version"] == 1 and shown["taxonomy"]["based_on"] == 1
    old = await client.call("kb.taxonomy", {"kb": kb, "version": 1})
    assert len(old["taxonomy"]["categories"]) == 4


async def test_a_stale_version_and_a_bad_body_are_refused(client: InProcessClient, kb: str) -> None:
    await save(client, kb, taxonomy=BODY)
    with pytest.raises(TctError) as stale:
        await save(client, kb, version=7, taxonomy=BODY)
    assert stale.value.data["reason"] == "stale"
    for bad in (
        [category("a"), category("a")],
        [category("a", parent="b")],
        [category("a", parent="b"), category("b", parent="a")],
        [category("a", name="CON")],
        [category("a", name="Same"), category("b", name="same")],
    ):
        with pytest.raises(TctError) as caught:
            await save(client, kb, taxonomy={"categories": bad})
        assert caught.value.code == ErrorCode.invalid_argument, bad


async def test_only_a_person_validates(client: InProcessClient, kb: str) -> None:
    model = {"actor": "mcp:x"}
    await client.engine.call("taxonomy.save", {"kb": kb, "taxonomy": BODY}, **model)
    validated = {"categories": [category("docs", status="validated")]}
    for params in ({"status": "validated"}, {"taxonomy": validated}):
        with pytest.raises(TctError) as caught:
            await client.engine.call("taxonomy.save", {"kb": kb, **params}, **model)
        assert caught.value.code == ErrorCode.approval_required
    done = await client.engine.call(
        "taxonomy.save", {"kb": kb, "status": "validated", "via": "elicitation"}, **model
    )
    assert done["status"] == "validated"


async def test_a_template_of_the_profile_seeds_a_draft(
    client: InProcessClient, tmp_path: Path
) -> None:
    base = tmp_path / "project"
    build_tree(base, 2)
    await client.call("kb.init", {"path": str(base), "profile": "is_it_project"})
    kb_id = (await client.open_kb(base))["kb_id"]
    shown = await client.call("kb.taxonomy", {"kb": kb_id})
    assert shown["templates"] == ["by_process", "by_work_package"]
    for name in shown["templates"]:
        assert (await save(client, kb_id, template=name))["version"] == 1
    with pytest.raises(TctError):
        await save(client, kb_id, template="by_life_domain")


def test_every_shipped_template_is_a_valid_taxonomy() -> None:
    from importlib import resources

    from telcontar.core import yamlfile

    folder = resources.files("telcontar").joinpath("profiles", "templates")
    names = [f for f in folder.iterdir() if f.name.endswith(".yaml")]
    assert len(names) == 4
    for source in names:
        raw = yamlfile.load(source.read_text(encoding="utf-8"))
        for lang in ("en", "fr", "de"):
            categories = [{**c, "name": c["name"][lang]} for c in raw["categories"]]
            taxonomy.TaxonomyBody.model_validate({**raw, "categories": categories})


async def test_an_unreadable_file_is_reported_and_skipped(client: InProcessClient, kb: str) -> None:
    await save(client, kb, taxonomy=BODY)
    folder = base_of(client, kb).layout.taxonomy
    (folder / "taxonomy-v2.yaml").write_text("a: &x 1\nb: *x\n", encoding="utf-8")
    (folder / "taxonomy-v3 (conflicted copy).yaml").write_text("x", encoding="utf-8")
    shown = await client.call("kb.taxonomy", {"kb": kb})
    assert shown["version"] == 1 and len(shown["problems"]) == 1
    # the next version does not overwrite the broken file
    await save(client, kb, status="validated")
    assert (await save(client, kb, taxonomy={"categories": [category("z")]}))["version"] == 3
    assert (folder / "taxonomy-v2.yaml").read_text(encoding="utf-8").startswith("a: &x")


async def test_placements_gaps_and_the_trust_rule(client: InProcessClient, kb: str) -> None:
    await save(client, kb, taxonomy=BODY)
    base = base_of(client, kb)
    model = taxonomy.get(base.layout, 1)
    zero = await doc_id(client, kb, "docs/file-0.txt")
    one = await doc_id(client, kb, "notes/file-1.txt")

    def item(doc: str, cat: str, **extra: Any) -> Placement:
        return Placement(doc=doc, category=cat, confidence=0.5, stage="llm", producer="m", **extra)

    args: dict[str, Any] = {"by": "t", "at": "2026-12-12T00:00:00Z", "person": False}
    saved = placements.save_placements(
        base, model, [item(zero, "docs"), item(one, "docs"), item("nope", "docs")], **args
    )
    assert saved.written == 2 and saved.dropped[0].reason == "unknown_doc"
    assert placements.save_placements(base, model, [item(zero, "docs")], **args).unchanged == 1
    refused = placements.save_placements(
        base, model, [item(zero, "docs", status="validated"), item(zero, "gone")], **args
    )
    assert [d.reason for d in refused.dropped] == ["confirmed", "unknown_category"]
    placements.save_placements(
        base, model, [item(zero, "docs", status="validated")], **{**args, "person": True}
    )
    kept = placements.save_placements(base, model, [item(zero, "notes")], **args)
    assert kept.dropped[0].reason == "confirmed"

    total = placements.summary(base, model)
    assert (total.documents, total.placed, total.in_place, total.misplaced) == (4, 2, 1, 1)
    assert total.unplaced == 2 and total.outside == 0
    gaps, truncated = placements.gaps(base, model, 2)
    assert truncated and len(gaps) == 2
    misplaced = next(g for g in placements.gaps(base, model, 99)[0] if g.kind == "misplaced")
    assert (misplaced.path, misplaced.expected) == ("notes/file-1.txt", "docs")


async def test_a_plan_of_a_taxonomy_checks_categories_and_marks_it_applied(
    client: InProcessClient, kb: str
) -> None:
    await save(client, kb, taxonomy=BODY)
    await save(client, kb, status="validated")
    zero = await doc_id(client, kb, "docs/file-0.txt")
    bad = await make_plan(client, kb, [{"op": "set_category", "doc": zero, "category": "ghost"}])
    shown = await preview(client, kb, bad)
    assert not shown["ok"] and shown["checks"][0]["code"] == "unknown_category"
    with pytest.raises(TctError):
        await client.call("plan.create", {"kb": kb, "title": "t", "taxonomy_version": 9})

    created = await client.call("plan.create", {"kb": kb, "title": "file", "taxonomy_version": 1})
    plan_id = created["plan_id"]
    await client.call(
        "plan.add_ops",
        {
            "kb": kb,
            "plan_id": plan_id,
            "ops": [{"op": "set_category", "doc": zero, "category": "docs"}],
        },
    )
    from tests.support.plans import apply_plan, approve

    token = await approve(client, kb, plan_id)
    assert (await apply_plan(client, kb, plan_id, token))["state"] == "succeeded"
    record = base_of(client, kb).records.get("placement", zero)
    assert record["category"] == "docs" and record["status"] == "applied"
    shown = await client.call("kb.taxonomy", {"kb": kb})
    assert shown["status"] == "applied" and shown["taxonomy"]["applied_by"] == [plan_id]


async def test_a_category_is_free_without_a_validated_taxonomy(
    client: InProcessClient, kb: str
) -> None:
    zero = await doc_id(client, kb, "docs/file-0.txt")
    ops = [{"op": "set_category", "doc": zero, "category": "anything"}]
    _, result = await approved_and_applied(client, kb, ops)
    assert result["counts"]["done"] == 1
