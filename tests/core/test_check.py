from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.userconfig import UserConfig
from tests.support.scan import base_of, open_client, put, scan_result, start


@pytest.fixture
async def client(tct_home: Path):
    async with open_client(tct_home) as instance:
        yield instance


async def findings(client: InProcessClient, kb: str, **params: Any) -> dict[str, dict[str, Any]]:
    result = await client.call("kb.check", {"kb": kb, **params})
    return {f["kind"]: f for f in result["findings"]}


async def test_before_a_scan_nothing_is_checked(client: InProcessClient, tmp_path: Path) -> None:
    (tmp_path / "base").mkdir()
    kb = await start(client, tmp_path / "base")
    found = await findings(client, kb)
    assert {f["status"] for f in found.values()} == {"not_checked"}
    assert {f["reason"] for f in found.values()} == {"no_scan"}


async def test_each_finding_says_what_and_who_deals_with_it(
    client: InProcessClient, tmp_path: Path
) -> None:
    root = tmp_path / "base"
    put(root, "work/plan v2.txt", "the new plan")
    put(root, "work/plan v1.txt", "the old plan")
    put(root, "work/copy.txt", "the new plan")
    put(root, "archives/older.txt", "a very old plan")
    put(root, "work/draft .txt", "a draft")
    put(root, "work/" + "d" * 120 + "/" + "e" * 120 + "/" + "f" * 160 + ".txt", "deep")
    kb = await start(client, root)
    await scan_result(client, kb)
    ids = {
        d["path"]: d["doc_id"]
        for d in (await client.call("doc.list", {"kb": kb, "limit": 100}))["items"]
    }
    for newer, older in (("work/plan v2.txt", "work/plan v1.txt"),
                         ("work/plan v2.txt", "archives/older.txt")):  # fmt: skip
        relation = {
            "type": "SUPERSEDES",
            "from": ids[newer],
            "to": ids[older],
            "source": "fulltext",
        }
        await client.call("graph.upsert", {"kb": kb, "relations": [relation]})
    records = base_of(client, kb).records
    for ku_id, path in (("a", "work/plan v2.txt"), ("b", "work/draft .txt")):  # two texts read
        fragment = f"{records.get('doc', ids[path])['content_id']}#0"
        records.upsert("ku", ku_id, {"type": "decision", "provenance": {"fragment": fragment}})
    records.upsert("contradiction", "a|b", {"kus": ["a", "b"], "status": "open", "why": "dates"})
    before = sorted(p.as_posix() for p in root.rglob("*"))

    found = await findings(client, kb)
    assert found["duplicates"]["count"] == 1 and found["duplicates"]["journey"] == "tct-check"
    [old] = found["superseded_in_reference"]["items"]  # the archived one is where it belongs
    assert (old["path"], old["detail"]) == ("work/plan v1.txt", "work/plan v2.txt")
    assert found["open_contradictions"]["items"][0]["detail"] == "dates"
    assert found["outside_plan"]["reason"] == "no_taxonomy"
    assert [i["path"] for i in found["long_paths"]["items"]][0].endswith("f.txt")
    assert any(i["path"] == "work/draft .txt" for i in found["nonconforming_names"]["items"])
    assert found["low_reliability"]["status"] in ("ok", "found")
    one = await findings(client, kb, limit=1)
    assert len(one["duplicates"]["items"]) == 1
    assert sorted(p.as_posix() for p in root.rglob("*")) == before

    await client.call("taxonomy.save", {"kb": kb, "taxonomy": {"categories": [
        {"id": "bills", "name": "Bills"}]}})  # fmt: skip
    await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
    outside = (await findings(client, kb))["outside_plan"]
    assert outside["status"] == "found"
    assert "archives/older.txt" not in [i["path"] for i in outside["items"]]


async def test_a_base_whose_text_stays_local_gives_a_model_no_name_built_from_it(
    client: InProcessClient, tmp_path: Path
) -> None:
    put(tmp_path / "base", "a.txt", "text")
    kb = await start(client, tmp_path / "base", "is_it_project")
    await scan_result(client, kb)
    fields = {
        name: {"value": value, "source": "local_llm", "confidence": 0.9, "producer": "test"}
        for name, value in (("title", "Secret merger"),)
    }
    await client.call("doc.set_metadata", {"kb": kb, "doc": "a.txt", "fields": fields})
    await client.call("taxonomy.save", {"kb": kb, "taxonomy": {
        "categories": [{"id": "n", "name": "Notes"}],
        "conventions": {"naming": "{title}"}}})  # fmt: skip
    await client.call("taxonomy.save", {"kb": kb, "status": "validated"})

    async def names() -> str:
        result = await client.engine.call("kb.check", {"kb": kb}, actor="mcp:test")
        return str(next(f for f in result["findings"] if f["kind"] == "nonconforming_names"))

    assert "Secret merger" in await names()
    client.engine.config = UserConfig.model_validate({"egress": {"mode": "local_only"}})
    assert "Secret merger" not in await names()
