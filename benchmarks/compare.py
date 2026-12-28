"""``uv run python -m benchmarks.run compare --work DIR``: the same questions asked of Claude Code
with and without telcontar, on a messy folder and on the same folder cleaned with telcontar (BL49).

Four cells: (messy or clean) x (without or with telcontar). Every cell gets the same model, prompt
and built-in tools, and one new session per question. "With" adds the MCP server and the skills;
"without" works on a copy that has no ``.tct``. Nothing but the ground truth scores the answers.

The cleaning is done by the skills, never from the ground truth. The harness plays the user and
accepts every proposal unchanged.

What is done is kept in ``DIR/results.jsonl``: a run that stops (plan limit, network) goes on where
it was. ``DIR`` must be outside the repository, away from its ``CLAUDE.md`` and the ground truth.
The sessions count on the Claude plan of the person who runs this: ``--questions`` limits them.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from benchmarks.corpusgen.cache import REPO_ROOT, copy_tree, ensure_corpus, load_ground_truth
from benchmarks.headless import Session, run
from telcontar.core.client import ClientBase
from telcontar.core.errors import TctError
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from telcontar.daemon.client import DaemonClient

CELLS = ("messy-without", "messy-with", "clean-without", "clean-with")
PROMPT = """Réponds à la question à partir des documents de ce dossier. Si un document en remplace un autre, seul le plus récent compte.

Question : {question}

Termine par ces deux lignes, sans rien après :
REPONSE: <la réponse, en une phrase>
SOURCES: <les fichiers qui la donnent, chemins relatifs au dossier, séparés par " | ">"""

FACTS: dict[str, tuple[str, str | None]] = {
    # start of the question: (what a right answer holds, what the replaced one held)
    "À quelle date est prévue la bascule": (r"avril 2027|01/04/2027|2027-04-01", r"janvier 2027"),
    "Quel jour du mois les éléments": (r"\b18\b", r"\b22\b"),
    "Combien de bulletins": (r"4 ?350", None),
    "Quel est le délai maximal": (r"\b48 ?h", None),
    "Quel mode de pointage": (r"badgeuse", r"mobile|telephone"),
    "Combien d'établissements": (r"\btrois\b|\b3\b", r"\bcinq\b|\b5\b"),
    "Sous quel délai un manager": (r"(\bcinq\b|\b5\b).*ouvre", None),
    "Jusqu'à quand les soldes": (r"31 mai", None),
    "Quelle solution est retenue": (r"connecteur standard", r"passerelle"),
    "Au bout de combien de temps les cand": (r"\b(deux|2) ans", None),
    "Qui s'est engagé": (r"roussel", None),
    "Quel est le budget annuel": (r"620 ?(000|k)", r"540 ?(000|k)"),
    "Quand se déroulera": (r"15 janvier 2027|15/01/2027|2027-01-15", None),
    "Quel protocole": (r"openid|oidc", r"saml"),
    "À quelle fréquence": (r"trimestr|trois mois|3 mois", None),
    "Sous quel format": (r"\bcsv\b", None),
    "Combien d'années": (r"\bcinq\b|\b5\b", r"\bdeux\b|\b2\b"),
    "Quand le dernier chargement": (r"12 fevrier 2027|12/02/2027|2027-02-12", None),
    "Combien de temps les bulletins": (r"cinquante ans|50 ans", None),
    "Où sont hébergées": (r"france|francais", r"union europeenne|\bue\b"),
    "Quel taux de disponibilité": (r"99[,.]5", None),
    "Comment le projet définit-il": (r"durees? contractuelles?", None),
    "Quel enseignement": (r"matricules?", None),
    "Quel risque pèse": (r"doublons?", None),
}
VERSION_MARK = re.compile(r"([ _](v\d+|final|\d{4}-\d\d-\d\d))+$")
MAX_TURNS, TIMEOUT = 40, 600
BATCHES = 2
"""Batches of the analysis in one session: more of them fill its context."""


def fold(text: str) -> str:
    """Lower case, no accent, one kind of space: models write 4\u202f350 and 4 350."""
    plain = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).lower().split())


def questions(truth: dict[str, Any]) -> list[dict[str, Any]]:
    """The facts of the corpus, then "which file is in force?" for each family of versions."""
    content = {d["path"]: d["content_id"] for d in truth["documents"]}
    asked = []
    for item in truth["questions"]:
        right, stale = next(v for start, v in FACTS.items() if item["q"].startswith(start))
        sources = [content[s.split("#")[0]] for s in item["sources"]]
        asked.append({"q": item["q"], "right": right, "stale": stale, "sources": sources})
    facts = len(asked)
    for bundle in truth["bundles"]:
        roles = {m["doc"]: m["role"] for m in bundle["members"]}
        if set(roles.values()) != {"canonical", "superseded"}:
            continue
        current = next(doc for doc, role in roles.items() if role == "canonical")
        title = VERSION_MARK.sub("", Path(current).stem)
        same = [p for p, cid in content.items() if title in p and p not in roles]
        if any(content[p] != content[current] for p in same):
            continue  # another document has this title: the question has two answers
        old = [content[doc] for doc, role in roles.items() if role == "superseded"]
        q = (
            f"Quel fichier est la version en vigueur du document « {title} » ? "
            "Dans SOURCES, mets ce seul fichier."
        )
        asked.append({"q": q, "sources": [content[current]], "old": old})
    for n, version in enumerate(asked[facts:]):  # both kinds from the start: a pilot sees the two
        asked.remove(version)
        asked.insert(3 + 5 * n, version)
    return asked


def hash_of(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def score(question: dict[str, Any], text: str, root: Path) -> dict[str, bool]:
    """``right``, ``stale`` (the replaced value, or an old version) and ``cited`` (a file with the
    very bytes of the source, whatever its name and folder are now)."""
    said = re.findall(r"^\W*R[EÉ]PONSE\W*:(.*)$", text, re.M)
    listed = re.findall(r"^\W*SOURCES\W*:(.*)\Z", text, re.M | re.S)  # on one line or as a list
    files = []
    for name in re.split(r"[|\n]", listed[-1] if listed else ""):
        path = root / re.sub(r"^\s*[-*•]\s+", "", name).strip("`*\"' ").split("#")[0]
        if name.strip() and path.is_relative_to(root) and path.is_file():
            files.append(hash_of(path))
    cited = any(f in question["sources"] for f in files)
    if "old" in question:
        first = files[0] if files else None  # the answer is a file: the first one named
        return {
            "right": first in question["sources"],
            "stale": first in question["old"],
            "cited": cited,
        }
    answer = fold(said[-1] if said else "")
    right = bool(re.search(question["right"], answer))
    stale = not right and bool(question["stale"] and re.search(question["stale"], answer))
    return {"right": right, "stale": stale, "cited": cited}


class Results:
    """The file of what was measured: one line per session, written as soon as it ends."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.rows: list[dict[str, Any]] = []
        if path.exists():
            self.rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def add(self, row: dict[str, Any]) -> None:
        self.rows.append(row)
        with self.path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [row for row in self.rows if row["kind"] == kind]


Ask = Callable[..., Session]


async def _job(client: ClientBase, method: str, params: dict[str, Any]) -> dict[str, Any]:
    started = await client.call(method, params)
    if not started.get("job_id"):
        return started
    status = await client.job_wait(started["job_id"], 3600)
    if status["state"] != "succeeded":
        raise RuntimeError(f"{method}: {status['error']}")
    return dict(status["result"])


async def _apply(client: ClientBase, kb: str, plan_id: str) -> None:
    shown = await client.call("plan.preview", {"kb": kb, "plan_id": plan_id})
    if not shown["ok"]:
        raise RuntimeError(f"plan {plan_id} fails its checks: {shown}")
    wire = {"kb": kb, "plan_id": plan_id, "confirm_token": shown["confirm_token"]}
    await _job(client, "plan.apply", wire)


async def scanned(client: ClientBase, root: Path, profile: str) -> str:
    if not (root / ".tct").exists():
        await client.call("kb.init", {"path": str(root), "profile": profile})
    kb = (await client.open_kb(root))["kb_id"]
    await _job(client, "kb.scan", {"kb": kb})
    return str(kb)


async def clean(
    client: ClientBase, root: Path, profile: str, ask: Ask, results: Results, model: str
) -> None:
    """Clean ``root`` as the skills say. Each step is recorded: a new run goes on after the last."""
    done = {row["step"] for row in results.of("clean")}

    async def session(prompt: str) -> dict[str, Any]:
        said = await asyncio.to_thread(ask, prompt, root, max_turns=150, timeout=3600)
        row = {k: v for k, v in said.as_dict().items() if k not in ("text", "calls")}
        results.add({"kind": "clean_session"} | row)  # now: a step that stops has still cost this
        if said.failed:
            raise RuntimeError(f"a cleaning session did not finish: {said.failed}")
        return row

    async def step(name: str, work: Callable[[], Any]) -> None:
        if name in done:
            return
        started = time.monotonic()
        sessions: list[dict[str, Any]] = await work() or []
        seconds = round(time.monotonic() - started, 1)
        own = round(seconds - sum(s["seconds"] for s in sessions), 1)
        results.add({"kind": "clean", "step": name, "own_seconds": own, "sessions": len(sessions)})
        print(f"clean: {name}, {len(sessions)} sessions, {seconds} s", file=sys.stderr)

    kb = await scanned(client, root, profile)

    async def duplicates() -> None:
        ids: dict[str, str] = {}
        cursor = None
        while True:
            page = await client.call("doc.list", {"kb": kb, "cursor": cursor, "limit": 500})
            ids |= {d["path"]: d["doc_id"] for d in page["items"]}
            if (cursor := page["next_cursor"]) is None:
                break
        groups = (await client.call("kb.duplicates", {"kb": kb}))["groups"]
        ops = [
            {"op": "trash", "doc": ids[path], "reason": "exact_duplicate_non_canonical"}
            for group in groups
            for path in group["paths"]
            if path != group["canonical"]["path"]
        ]
        if ops:
            plan = await client.call("plan.create", {"kb": kb, "title": "Exact duplicates"})
            await client.call("plan.add_ops", {"kb": kb, "plan_id": plan["plan_id"], "ops": ops})
            await _apply(client, kb, plan["plan_id"])

    async def read() -> list[dict[str, Any]]:
        sessions: list[dict[str, Any]] = []
        left = None
        while True:
            work = await _job(client, "kb.analyze", {"kb": kb, "depth": "L2", "model": model})
            if not work["items"] or (left is not None and work["items"] >= left):
                return sessions  # all read, or a session changed nothing
            left = work["items"]
            sessions.append(
                await session(
                    f"Use the skill telcontar:tct-analyse-document. The worklist {work['worklist_id']} "
                    f"is ready and the user agreed to its estimate: start at step 5. Do {BATCHES} "
                    "batches, then stop."
                )
            )

    async def bundles() -> list[dict[str, Any]]:
        first = await session(
            "Use the skill telcontar:tct-bundles, steps 2 and 3, for the versions of a same "
            "document. Leave the groups whose only signal is ku_pairs. Record each bundle as "
            "proposed, then stop: the user decides after you."
        )
        rows = (await client.call("bundle.review", {"kb": kb}))["rows"]
        accepted = [{"doc_id": r["doc_id"], "action": "accept"} for r in rows if not r["decided"]]
        if not accepted:
            return [first]
        await client.call("bundle.decide", {"kb": kb, "decisions": accepted})
        second = await session(
            "Use the skill telcontar:tct-bundles, step 7: the user validated the bundles. Act on "
            "their roles in one plan and apply it, then stop."
        )
        return [first, second]

    async def taxonomy() -> list[dict[str, Any]]:
        made = await session(
            "Use the skill telcontar:tct-taxonomy, steps 1 to 4. The user looks for a document by "
            "activity of the project, then by kind. Save the draft, then stop."
        )
        await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
        return [made]

    async def filing() -> list[dict[str, Any]]:
        run_id = (await _job(client, "placement.suggest", {"kb": kb}))["run_id"]
        page = {"kb": kb, "run_id": run_id, "undecided_only": True, "limit": 1}
        sessions: list[dict[str, Any]] = []
        left = (await client.call("placement.page", page))["total"]
        while left:
            sessions.append(
                await session(
                    f"Use the skill telcontar:tct-ventilate, step 3 only, for the run {run_id}. Do "
                    f"{BATCHES} batches, then stop: no review and no plan."
                )
            )
            before, left = left, (await client.call("placement.page", page))["total"]
            if left >= before:
                break
        rows = (await client.call("placement.page", {"kb": kb, "run_id": run_id, "limit": 5000}))[
            "rows"
        ]
        agreed = [{"doc": r["doc_id"], "category": r["category"]} for r in rows if r["category"]]
        for start in range(0, len(agreed), 200):
            batch = agreed[start : start + 200]
            wire = {"kb": kb, "run_id": run_id, "placements": batch, "source": "human"}
            await client.call("placement.set", wire)
        await _plan_of(client, kb, run_id)
        return sessions

    async def names() -> list[dict[str, Any]]:
        made = await session(
            "Use the skill telcontar:tct-check, section Names, steps 1 and 2: propose one naming "
            "convention with policy_propose, then stop. The user answers after you."
        )
        versions = (await client.call("kb.policy", {"kb": kb}))["versions"]
        newest = max((v for v in versions if v["status"] == "proposed"), key=lambda v: v["version"])
        wire = {"kb": kb, "version": newest["version"], "digest": newest["digest"]}
        await client.call("policy.approve", wire)
        await _job(client, "naming.apply", {"kb": kb})
        return [made]

    # The bundles come before the names: a naming convention drops the marks of a version.
    await step("duplicates", duplicates)
    await step("read", read)
    await step("bundles", bundles)
    await step("taxonomy", taxonomy)
    await step("filing", filing)
    await step("names", names)


async def _plan_of(client: ClientBase, kb: str, run_id: str) -> None:
    wire = {"kb": kb, "run_id": run_id, "rationale": "File the documents in their categories."}
    try:
        made = await client.call("placement.plan", wire)
    except TctError as error:
        if (error.data or {}).get("reason") != "nothing_to_do":
            raise
        return
    await _apply(client, kb, made["plan_id"])


def lost(truth: dict[str, Any], asked: list[dict[str, Any]], root: Path) -> list[str]:
    """The questions whose source is no longer among the files of ``root``."""
    here = {hash_of(p) for p in root.rglob("*") if p.is_file() and ".tct" not in p.parts}
    return [q["q"] for q in asked if not set(q["sources"]) & here]


def whole(copy: Path, make: Callable[[Path], Any]) -> Path:
    """``copy``, made once: a copy that stopped halfway never takes its name."""
    if not copy.exists():
        part = copy.with_name(copy.name + ".part")
        shutil.rmtree(part, ignore_errors=True)
        part.parent.mkdir(parents=True, exist_ok=True)
        make(part)
        part.rename(copy)
    return copy


def without_tct(root: Path, copy: Path) -> Path:
    skip = shutil.ignore_patterns(".tct")
    return whole(copy, lambda part: shutil.copytree(root, part, ignore=skip))


def _tokens(sessions: list[dict[str, Any]]) -> dict[str, int]:
    kinds = ("fresh", "cache_write", "cache_read", "output")
    return {k: sum(s["tokens"].get(k, 0) for s in sessions) for k in kinds}


def report(results: Results, planned: int) -> dict[str, Any]:
    """The figures of each cell on the questions that every cell answered, so they compare."""
    by_cell: dict[str, dict[str, Any]] = {cell: {} for cell in CELLS}
    for row in results.of("answer"):
        by_cell[row["cell"]][row["q"]] = row
    answered_by = [set(rows) for rows in by_cell.values() if rows]
    common = set.intersection(*answered_by) if answered_by else set()
    # A session that was stopped does not say what it cost: its question has no cost in any cell.
    priced = {q for q in common if all(r[q]["failed"] != "timeout" for r in by_cell.values() if r)}
    cells = {}
    for cell, answered in by_cell.items():
        rows = [answered[q] for q in sorted(common) if q in answered]
        paid = [answered[q] for q in sorted(priced) if q in answered]
        if rows:
            cells[cell] = {
                **{k: sum(r[k] for r in rows) for k in ("right", "stale", "cited")},
                "not_finished": sum(bool(r["failed"]) for r in rows),
                "median_seconds": statistics.median(r["seconds"] for r in rows),
                "tokens": _tokens(paid),
                "cost_usd": round(sum(r["cost_usd"] for r in paid), 2),
            }
    out: dict[str, Any] = {"questions": len(common), "priced": len(priced), "planned": planned}
    out["cells"] = cells
    steps = results.of("clean")
    if steps:
        sessions = results.of("clean_session")
        cost = sum(s["cost_usd"] for s in sessions)
        out["cleaning"] = {
            "sessions": len(sessions),
            "seconds": round(
                sum(r["own_seconds"] for r in steps) + sum(s["seconds"] for s in sessions)
            ),
            "tokens": _tokens(sessions),
            "cost_usd": round(cost, 2),
            "steps": {row["step"]: row["sessions"] for row in steps},
        }
        if priced and {"messy-without", "clean-with"} <= set(cells):
            saved = cells["messy-without"]["cost_usd"] - cells["clean-with"]["cost_usd"]
            each = saved / len(priced)
            out["cleaning"]["paid_back_after"] = round(cost / each) if each > 0 else None
    if common and {"messy-without", "clean-with"} <= set(cells):
        pairs = [
            (by_cell["messy-without"][q]["right"], by_cell["clean-with"][q]["right"])
            for q in common
        ]
        names = {"both": (1, 1), "only_without": (1, 0), "only_with": (0, 1), "none": (0, 0)}
        out["messy_without_against_clean_with"] = {k: pairs.count(v) for k, v in names.items()}
    out["models"] = sorted({r["model"] for r in results.of("answer")})
    return out


async def compare(
    work: Path, size: str, model: str, count: int, cells: list[str], *, claude: str = "claude"
) -> dict[str, Any]:
    if work.resolve().is_relative_to(REPO_ROOT):
        raise SystemExit("--work must be outside the repository: its CLAUDE.md would load")
    source = ensure_corpus("sirh", size)
    truth = load_ground_truth(source)
    asked = questions(truth)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    results = Results(work / "results.jsonl")
    setup = {"kind": "setup", "model": model, "size": size}
    if results.rows and results.of("setup") != [setup]:
        raise SystemExit(f"{work} holds the results of another model or size: give a new folder")
    if not results.rows:
        results.add(setup)
    roots = {"messy": work / "a" / "documents", "clean": work / "b" / "documents"}
    homes = {"messy": work / "home-a", "clean": work / "home-b"}
    needed = [side for side in roots if any(cell.startswith(side) for cell in cells)]
    copies = {}
    for side in needed:
        whole(roots[side], lambda part: copy_tree(source, part))
        update_user_config(TctHome(homes[side]), {"approval": {"mode": "never"}})
    try:
        for side in needed:
            async with DaemonClient(TctHome(homes[side])) as client:
                if side == "messy":
                    await scanned(client, roots[side], truth["profile"])
                else:

                    def ask(prompt: str, cwd: Path, **limits: Any) -> Session:
                        return run(
                            prompt, cwd, model=model, home=homes["clean"], claude=claude, **limits
                        )

                    await clean(client, roots[side], truth["profile"], ask, results, model)
            copies[side] = without_tct(roots[side], work / f"{side[0]}-plain" / "documents")
        have = {(row["cell"], row["q"]) for row in results.of("answer")}
        for question in asked[:count]:
            for cell in cells:  # one after the other: they are timed
                if (cell, question["q"]) in have:
                    continue
                side, tools = cell.split("-")
                root = roots[side] if tools == "with" else copies[side]
                home = homes[side] if tools == "with" else None
                said = run(
                    PROMPT.format(question=question["q"]),
                    root,
                    model=model,
                    home=home,
                    max_turns=MAX_TURNS,
                    timeout=TIMEOUT,
                    claude=claude,
                )
                row = {"kind": "answer", "cell": cell, "q": question["q"], **said.as_dict()}
                results.add(row | score(question, said.text, root))
                print(f"{cell}: {results.rows[-1]['right']} {question['q']}", file=sys.stderr)
    finally:
        for side in needed:
            env = {**os.environ, "TCT_HOME": str(homes[side])}
            stop = [sys.executable, "-m", "telcontar", "daemon", "--stop"]
            subprocess.run(stop, stdout=subprocess.DEVNULL, env=env)
    out = {"corpus": f"sirh-{size}", **report(results, len(asked))}
    if "clean" in needed:
        out["sources_lost"] = lost(truth, asked, roots["clean"])
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run compare", description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="a folder outside the repository")
    parser.add_argument("--size", default="S", choices=["S", "M"])
    parser.add_argument("--model", required=True)
    parser.add_argument("--questions", type=int, default=5, help="how many questions per cell")
    parser.add_argument("--cells", default=",".join(CELLS), help="some of: " + ", ".join(CELLS))
    args = parser.parse_args(argv)
    cells = args.cells.split(",")
    if set(cells) - set(CELLS):
        parser.error("unknown cell")
    found = asyncio.run(compare(args.work, args.size, args.model, args.questions, cells))
    print(json.dumps(found, indent=2, ensure_ascii=False))
    return 0
