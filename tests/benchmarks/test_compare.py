"""The benchmark with and without telcontar (BL49): what surrounds the model. No model here."""

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from benchmarks import compare
from benchmarks.compare import Results, clean, fold, lost, questions, report, score
from benchmarks.corpusgen.cache import REPO_ROOT, ensure_corpus, load_ground_truth
from benchmarks.headless import Session
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from tests.support.corpora import copy_corpus
from tests.support.scan import open_client

SOURCE = ensure_corpus("sirh", "S")
TRUTH = load_ground_truth(SOURCE)


def said(answer: str, *files: str) -> str:
    return f"Voici.\n\nREPONSE: {answer}\n**SOURCES:** {' | '.join(files)}"


def test_the_truth_is_right_and_the_replaced_value_is_stale(tmp_path: Path) -> None:
    statements = {k["id"]: k for k in TRUTH["knowledge_units"]}
    by_fragment: dict[str, list[str]] = {}
    for unit in statements.values():
        by_fragment.setdefault(unit["fragment"], []).append(unit["statement"])
    asked = {q["q"]: q for q in questions(TRUTH)}
    olds = 0
    for item in TRUTH["questions"]:
        question = asked[item["q"]]
        assert score(question, said(item["answer"]), tmp_path)["right"], item["q"]
        assert not score(question, said("Je ne sais pas."), tmp_path)["right"]
        for fragment in item["superseded_sources"]:
            marks = [score(question, said(s), tmp_path) for s in by_fragment[fragment]]
            assert any(m["stale"] for m in marks) and not any(m["right"] for m in marks), item["q"]
            olds += 1
    assert olds == 9


def test_a_source_that_was_renamed_and_moved_is_still_cited(tmp_path: Path) -> None:
    item = TRUTH["questions"][0]
    question = questions(TRUTH)[0]
    source = item["sources"][0].split("#")[0]
    (tmp_path / "Ailleurs").mkdir()
    shutil.copy(SOURCE / "tree" / source, tmp_path / "Ailleurs" / "autre nom.docx")
    assert score(question, said("x", "`Ailleurs/autre nom.docx#section=1`"), tmp_path)["cited"]
    for wrong in ("absent.docx", "", "../../etc/passwd", "/etc/passwd"):
        assert not score(question, said("x", wrong), tmp_path)["cited"]
    assert fold("4\u202f350 Élevé") == "4 350 eleve"


def test_the_version_in_force_is_the_first_file_named(tmp_path: Path) -> None:
    versions = [q for q in questions(TRUTH) if "old" in q]
    assert len(versions) >= 4 and "old" in questions(TRUTH)[3]  # a pilot of five sees one
    paths = {d["content_id"]: d["path"] for d in TRUTH["documents"]}
    question = versions[0]
    new, old = paths[question["sources"][0]], paths[question["old"][0]]
    root = SOURCE / "tree"
    assert score(question, said("x", new, old), root)["right"]
    assert score(question, said("x", old, new), root) == {
        "right": False,
        "stale": True,
        "cited": True,
    }


async def test_the_cleaning_plays_the_user_and_goes_on_where_it_was(tmp_path: Path) -> None:
    """The model of this test does one act of each step, by the same commands as the tools."""
    root = tmp_path / "work" / "documents"
    root.parent.mkdir()
    copy_corpus(SOURCE, root)
    update_user_config(TctHome(tmp_path / "home"), {"approval": {"mode": "never"}})
    prompts: list[str] = []
    loop = asyncio.get_running_loop()
    results = Results(tmp_path / "results.jsonl")
    async with open_client(tmp_path / "home") as client:

        async def act(prompt: str) -> None:
            kb = (await client.open_kb(root))["kb_id"]

            async def call(method: str, **params: Any) -> Any:
                return await client.engine.call(method, {"kb": kb, **params}, actor="mcp:model")

            if "tct-bundles, steps 2" in prompt:
                docs = (await client.call("doc.list", {"kb": kb, "limit": 500}))["items"]
                family = sorted(
                    d["doc_id"]
                    for d in docs
                    if "Atelier formation" in d["path"] and " v" in d["path"]
                )
                roles = ["canonical"] + ["superseded"] * (len(family) - 1)
                members = [
                    {"doc": d, "role": r, "why": "x"} for d, r in zip(family, roles, strict=True)
                ]
                older = [{"type": "SUPERSEDES", "from": family[0], "to": d} for d in family[1:]]
                await call("bundle.upsert", subject="Atelier", members=members, relations=older)
            elif "tct-taxonomy" in prompt:
                body = {"id": "steering", "name": "Pilotage", "match": {"folders": ["COPIL"]}}
                await call("taxonomy.save", taxonomy={"categories": [body]})
            elif "policy_propose" in prompt:
                rules = {"naming": {"pattern": "{date:%Y-%m-%d} {title}"}}
                await call("policy.propose", policy=rules, rationale="dates first")

        def ask(prompt: str, cwd: Path, **limits: Any) -> Session:
            prompts.append(prompt)
            asyncio.run_coroutine_threadsafe(act(prompt), loop).result(120)
            return Session(model="stub", tokens={"output": 1}, cost_usd=1.0)

        await clean(client, root, TRUTH["profile"], ask, results, "stub")
        first = len(prompts)
        await clean(client, root, TRUTH["profile"], ask, Results(results.path), "stub")
        kb = (await client.open_kb(root))["kb_id"]
        assert (await client.call("kb.duplicates", {"kb": kb}))["groups"] == []
        names = [
            d["path"] for d in (await client.call("doc.list", {"kb": kb, "limit": 500}))["items"]
        ]
    assert len(prompts) == first == 6  # nothing is done twice
    assert [row["step"] for row in results.of("clean")] == [
        "duplicates", "read", "bundles", "taxonomy", "filing", "names",
    ]  # fmt: skip
    assert any(name.startswith("Pilotage/") for name in names)
    assert lost(TRUTH, questions(TRUTH), root) == []
    assert report(results, 28)["cleaning"]["sessions"] == 6


STUB = """#!{python}
import json, os, sys
sys.stdin.read()
servers = json.loads(sys.argv[sys.argv.index("--mcp-config") + 1])["mcpServers"]
with open({log!r}, "a") as log:
    log.write(json.dumps([sorted(servers), os.getcwd()]) + "\\n")
found = [{{"name": name, "status": "connected"}} for name in servers]
print(json.dumps({{"type": "system", "subtype": "init", "mcp_servers": found, "model": "stub",
                  "claude_code_version": "0"}}))
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "num_turns": 1,
                  "result": "REPONSE: avril 2027\\nSOURCES: x", "total_cost_usd": 0.5,
                  "usage": {{"input_tokens": 3, "output_tokens": 2}}}}))
"""


async def test_a_run_started_again_repeats_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    log, stub = tmp_path / "log", tmp_path / "claude"
    stub.write_text(STUB.format(python=sys.executable, log=str(log)))
    stub.chmod(0o755)

    async def tidy(client: Any, root: Path, profile: str, *_: Any) -> None:
        await compare.scanned(client, root, profile)

    monkeypatch.setattr(compare, "clean", tidy)  # tested above; here only the questions count
    work = tmp_path / "work"
    cells = ["messy-without", "messy-with"]
    await compare.compare(work, "S", "stub", 1, cells, claude=str(stub))
    found = await compare.compare(work, "S", "stub", 2, cells, claude=str(stub))
    sessions = [json.loads(line) for line in log.read_text().splitlines()]
    assert [s[0] for s in sessions] == [[], ["telcontar"]] * 2
    plain = Path(sessions[0][1])
    assert not (plain / ".tct").exists() and (Path(sessions[1][1]) / ".tct").exists()
    assert found["questions"] == 2 and found["planned"] == 28
    assert found["cells"]["messy-with"]["right"] == 1
    assert found["cells"]["messy-without"]["tokens"]["fresh"] == 6


def test_the_prompt_never_names_telcontar_and_the_work_stays_outside() -> None:
    assert "telcontar" not in compare.PROMPT.lower()
    with pytest.raises(SystemExit):
        asyncio.run(compare.compare(REPO_ROOT / "x", "S", "stub", 1, ["messy-without"]))


def test_the_report_compares_only_what_every_cell_answered(tmp_path: Path) -> None:
    results = Results(tmp_path / "r.jsonl")
    sessions = [{"tokens": {"output": 5}, "cost_usd": 6.0}]
    results.add({"kind": "clean", "step": "read", "seconds": 9, "sessions": sessions})
    for cell, right, cost in (("messy-without", False, 3.0), ("clean-with", True, 1.0)):
        for q in ("a", "b")[: 2 if cell == "clean-with" else 1]:
            results.add(
                {"kind": "answer", "cell": cell, "q": q, "right": right, "stale": not right,
                 "cited": right, "failed": None, "seconds": 2, "tokens": {"output": 1},
                 "cost_usd": cost, "model": "m"}
            )  # fmt: skip
    found = report(results, 28)
    assert found["questions"] == 1 and found["cleaning"]["paid_back_after"] == 3
    pairs = found["messy_without_against_clean_with"]
    assert pairs == {"both": 0, "only_without": 0, "only_with": 1, "none": 0}
