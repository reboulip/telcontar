"""The benchmark with and without telcontar (BL49): what surrounds the model. No model here."""

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from benchmarks import compare
from benchmarks.compare import Results, clean, files_of, fold, lost, questions, report, score
from benchmarks.corpusgen.cache import REPO_ROOT, ensure_corpus, load_ground_truth
from benchmarks.headless import NotMeasured, Session, strays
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
    cut: list[str] = []
    loop = asyncio.get_running_loop()
    results = Results(tmp_path / "results.jsonl")
    async with open_client(tmp_path / "home") as client:

        async def act(prompt: str) -> None:
            kb = (await client.open_kb(root))["kb_id"]

            async def call(method: str, **params: Any) -> Any:
                return await client.engine.call(method, {"kb": kb, **params}, actor="mcp:model")

            if "tct-bundles, step 3" in prompt:
                docs = (await client.call("doc.list", {"kb": kb, "limit": 500}))["items"]
                versions = sorted(
                    (d["path"], d["doc_id"])
                    for d in docs
                    if "Atelier formation" in d["path"] and " v" in d["path"]
                )
                family = [doc_id for _, doc_id in reversed(versions)]  # the newest is in force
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
            if "tct-ventilate" in prompt and not cut:  # the plan limit, in the middle of a session
                cut.append(prompt)
                limit = NotMeasured("You've hit your 5-hour limit")
                limit.spent = Session(model="stub", tokens={"output": 1}, cost_usd=0.5)
                raise limit
            asyncio.run_coroutine_threadsafe(act(prompt), loop).result(120)
            return Session(model="stub", tokens={"output": 1}, cost_usd=1.0)

        with pytest.raises(NotMeasured):
            await clean(client, root, TRUTH["profile"], ask, results, "stub")
        await clean(client, root, TRUTH["profile"], ask, Results(results.path), "stub")
        first = len(prompts)
        await clean(client, root, TRUTH["profile"], ask, Results(results.path), "stub")
        kb = (await client.open_kb(root))["kb_id"]
        assert (await client.call("kb.duplicates", {"kb": kb}))["groups"] == []
        names = [
            d["path"] for d in (await client.call("doc.list", {"kb": kb, "limit": 500}))["items"]
        ]
    results = Results(results.path)
    assert len(prompts) == first  # nothing is done twice
    runs = {p.split("for the run ")[1].split(".")[0] for p in prompts if "tct-ventilate" in p}
    assert len(runs) == 1  # the run that was cut goes on with the same filing
    cleaning = report(results, 28)["cleaning"]
    assert cleaning["sessions"] == first and cleaning["cost_usd"] == first - 0.5
    assert cleaning["steps"]["read"] == 2  # a session that changed nothing gets a second chance
    assert cleaning["steps"]["filing"] == 3
    assert [row["step"] for row in results.of("clean")] == [
        "duplicates", "read", "bundles", "taxonomy", "filing", "names",
        "tidy", "knowledge",
    ]  # fmt: skip
    kept = {Path(name).name for name in files_of(root)}
    assert not kept & compare.SYSTEM_FILES and not any(name.startswith("~$") for name in kept)
    assert not any(name.startswith("_archive") for name in names)  # what a bundle replaced is gone
    assert any(name.startswith("Pilotage/") for name in names)
    assert lost(TRUTH, questions(TRUTH), root) == []


STUB = """#!{python}
import json, os, sys
sys.stdin.read()
open("../../notes.txt", "x").close()  # fails when the last session left its own
servers = json.loads(sys.argv[sys.argv.index("--mcp-config") + 1])["mcpServers"]
with open({log!r}, "a") as log:
    log.write(json.dumps([sorted(servers), os.getcwd()]) + "\\n")
found = [{{"name": name, "status": "connected"}} for name in servers]
print(json.dumps({{"type": "system", "subtype": "init", "mcp_servers": found, "model": "stub",
                  "claude_code_version": "0"}}))
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "num_turns": 1,
                  "result": "REPONSE: avril 2027\\nSOURCES: x", "total_cost_usd": 0.05,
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
    kept = sorted(p.name for p in (work / "transcripts").iterdir())
    assert kept[0] == "00-messy-with.jsonl" and len(kept) == 4
    assert found["cells"]["messy-with"]["right"] == 1
    assert found["cells"]["messy-without"]["tokens"]["fresh"] == 6


def test_the_prompt_never_names_telcontar_and_the_work_stays_outside() -> None:
    assert "telcontar" not in compare.PROMPT.lower()
    with pytest.raises(SystemExit):
        asyncio.run(compare.compare(REPO_ROOT / "x", "S", "stub", 1, ["messy-without"]))


def test_the_report_compares_only_what_every_cell_answered(tmp_path: Path) -> None:
    results = Results(tmp_path / "r.jsonl")
    spent = {"tokens": {"output": 5}, "cost_usd": 3.0, "seconds": 4}
    for _ in range(2):  # one of a step that stopped, one of its second run: both were paid
        results.add({"kind": "clean_session"} | spent)
    results.add({"kind": "clean", "step": "read", "own_seconds": 1, "sessions": 1})
    for cell, right, cost in (("messy-without", False, 3.0), ("clean-with", True, 1.0)):
        for q in ("a", "b")[: 2 if cell == "clean-with" else 1]:
            results.add(
                {"kind": "answer", "cell": cell, "q": q, "right": right, "stale": not right,
                 "cited": right, "failed": None, "seconds": 2, "tokens": {"output": 1},
                 "cost_usd": cost, "model": "m"}
            )  # fmt: skip
    found = report(results, 28)
    assert found["questions"] == 1 and found["cleaning"]["paid_back_after"] == 3
    held = report(results, 28, 0.9)["cells"]["clean-with"]  # it had cost 1.0
    assert (held["right"], held["not_finished"], held["cost_usd"]) == (0, 1, 0.9)
    assert (found["cleaning"]["cost_usd"], found["cleaning"]["seconds"]) == (6.0, 9)
    pairs = found["messy_without_against_clean_with"]
    assert pairs == {"both": 0, "only_without": 0, "only_with": 1, "none": 0}


def test_a_session_that_was_stopped_is_not_a_free_one(tmp_path: Path) -> None:
    results = Results(tmp_path / "r.jsonl")
    for cell in ("messy-without", "clean-with"):
        for q in ("a", "b"):
            stopped = cell == "messy-without" and q == "b"
            results.add(
                {"kind": "answer", "cell": cell, "q": q, "right": not stopped, "stale": False,
                 "cited": True, "failed": "timeout" if stopped else None, "seconds": 2,
                 "tokens": {} if stopped else {"output": 1},
                 "cost_usd": 0.0 if stopped else 2.0, "model": "m"}
            )  # fmt: skip
    found = report(results, 28)
    assert (found["questions"], found["priced"]) == (2, 1)
    assert [c["cost_usd"] for c in found["cells"].values()] == [2.0, 2.0]
    assert found["cells"]["messy-without"]["not_finished"] == 1


def test_an_answer_is_read_in_the_ways_a_model_writes_it(tmp_path: Path) -> None:
    question = questions(TRUTH)[0]
    paths = {d["content_id"]: d["path"] for d in TRUTH["documents"]}
    listed = f"RÉPONSE : le 1er avril 2027\n\nSOURCES :\n- `{paths[question['sources'][0]]}`\n- x"
    assert score(question, listed, SOURCE / "tree") == {
        "right": True,
        "stale": False,
        "cited": True,
    }


async def test_a_folder_holds_one_model_and_no_half_copy(tmp_path: Path) -> None:
    Results(tmp_path / "results.jsonl").add({"kind": "setup", "model": "a", "size": "S"})
    with pytest.raises(SystemExit, match="another model"):
        await compare.compare(tmp_path, "S", "b", 1, ["messy-without"])

    def half(part: Path) -> None:
        part.mkdir()
        raise OSError

    with pytest.raises(OSError):
        compare.whole(tmp_path / "copy", half)
    assert not (tmp_path / "copy").exists()
    assert compare.whole(tmp_path / "copy", Path.mkdir).is_dir()


def test_what_a_session_leaves_in_the_shared_folder_is_found(tmp_path: Path) -> None:
    before = {tmp_path / "old.py"}
    for name in ("old.py", "x.py", "x_42.py", "of-another-program"):
        (tmp_path / name).write_text("")
    said = [f"cat > {tmp_path}/x.py; cat {tmp_path}/old.py > {tmp_path}/x_$$.py"]
    assert [p.name for p in strays(said, before, tmp_path)] == ["x.py", "x_42.py"]


async def test_a_question_that_reaches_its_budget_has_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[float] = []

    def stopped(*_: Any, budget: float, **__: Any) -> Session:
        seen.append(budget)
        text = "REPONSE: avril 2027\nSOURCES: x"
        return Session(text=text, model="stub", cost_usd=budget, failed="budget")

    monkeypatch.setattr(compare, "run", stopped)
    found = await compare.compare(tmp_path / "w", "S", "stub", 1, ["messy-without"], budget=0.2)
    cell = found["cells"]["messy-without"]
    assert seen == [0.2] and (cell["right"], cell["not_finished"]) == (0, 1)
    assert cell["cost_usd"] == 0.2  # it was paid
