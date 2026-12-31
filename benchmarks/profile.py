"""``uv run python -m benchmarks.run profile --work DIR``: where the tokens and the time of a ``compare``
run went, from the transcripts it kept. No model runs.

A model reads its whole context again on each turn. So a tool result costs its size once for each
turn that follows, and what is loaded at the start costs its size on every turn. The tokens of a
turn are known; they are shared between the sources in proportion to their characters.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from benchmarks.compare import CELLS, Results, hash_of, questions
from benchmarks.corpusgen.cache import ensure_corpus, load_ground_truth

TCT = "mcp__telcontar__"


def source_of(block: dict[str, Any]) -> str:
    """A name for what a tool call read. ``sweep``: a script that reads the whole folder."""
    name = block["name"]
    if name.startswith(TCT):
        return "tct " + name.removeprefix(TCT)
    said = json.dumps(block["input"])
    if name == "Bash" and re.search(r"os\.walk|glob|rglob|find |zipfile|-r[a-zA-Z]* ", said):
        return "sweep"
    if name == "Read" and "tool-results" in said:
        return "sweep"  # the rest of an output that was too long to show
    return name


def session(path: Path, sources: set[str]) -> dict[str, Any]:
    """The turns of one session. ``sources``: the names of the files that hold the answer."""
    held: Counter[str] = Counter()  # characters in the context, by source
    carried: Counter[str] = Counter()  # tokens read again and again, by source
    calls: Counter[str] = Counter()
    called: dict[str, str] = {}
    seen: set[str] = set()
    out: dict[str, Any] = {"turns": 0, "start": 0, "end": 0, "found_at": None, "tool_seconds": 0.0}
    asked_at: dict[str, datetime] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        if event["type"] == "assistant":
            message = event["message"]
            if message["id"] not in seen:
                seen.add(message["id"])
                use = message["usage"]
                context = sum(
                    use.get(k) or 0
                    for k in (
                        "input_tokens",
                        "cache_creation_input_tokens",
                        "cache_read_input_tokens",
                    )
                )
                out["turns"] += 1
                out["start"] = out["start"] or context
                out["end"] = context
                carried["start"] += min(out["start"], context)
                total = held.total()
                for name, size in held.items():
                    carried[name] += round((context - out["start"]) * size / total)
            for block in message["content"]:
                held["own words"] += len(json.dumps(block, ensure_ascii=False))
                if block["type"] == "tool_use":
                    called[block["id"]] = source_of(block)
                    calls[called[block["id"]]] += 1
                    if at := event.get("timestamp"):
                        asked_at[block["id"]] = datetime.fromisoformat(at)
        elif event["type"] == "user":
            for block in event["message"]["content"]:
                if isinstance(block, dict) and block.get("type") == "text":
                    held["Skill"] += len(
                        block["text"]
                    )  # the text of a skill comes beside its result
                if not isinstance(block, dict) or block.get("type") != "tool_result":
                    continue
                text = json.dumps(block["content"], ensure_ascii=False)
                held[called[block["tool_use_id"]]] += len(text)
                if out["found_at"] is None and any(name in text for name in sources):
                    out["found_at"] = out["turns"]
                began = asked_at.get(block["tool_use_id"])
                if began and event.get("timestamp"):
                    ended = datetime.fromisoformat(event["timestamp"])
                    out["tool_seconds"] += (ended - began).total_seconds()
    return out | {"carried": dict(carried), "calls": dict(calls), "chars": dict(held)}


def profile(work: Path) -> dict[str, Any]:
    results = Results(work / "results.jsonl")
    size = results.of("setup")[0]["size"]
    corpus = ensure_corpus("sirh", size)
    asked = questions(load_ground_truth(corpus))
    folders = {"messy": work / "m-plain", "clean": work / "c-plain"}
    names: dict[str, dict[str, set[str]]] = {}
    for side, folder in folders.items():
        names[side] = defaultdict(set)
        for path in (p for p in folder.rglob("*") if p.is_file()):
            names[side][hash_of(path)].add(path.name)
    out: dict[str, Any] = {}
    for cell in CELLS:
        rows: list[dict[str, Any]] = []
        for row in results.of("answer"):
            number = next(n for n, q in enumerate(asked) if q["q"] == row["q"])
            path = work / "transcripts" / f"{number:02}-{cell}.jsonl"
            if row["cell"] != cell or not path.exists():
                continue
            sources = {n for s in asked[number]["sources"] for n in names[cell.split("-")[0]][s]}
            keep = {k: row[k] for k in ("q", "right", "stale", "cited", "seconds", "cost_usd")}
            rows.append(keep | {"n": number, "tokens": row["tokens"]} | session(path, sources))
        if not rows:
            continue
        carried: Counter[str] = Counter()
        calls: Counter[str] = Counter()
        for row in rows:
            carried.update(row["carried"])
            calls.update(row["calls"])
        out[cell] = {
            **{k: statistics.median(r[k] for r in rows) for k in ("turns", "start", "end")},
            "tool_seconds": round(statistics.median(r["tool_seconds"] for r in rows), 1),
            "found_at": statistics.median(r["found_at"] or r["turns"] for r in rows),
            "swept": sum("sweep" in r["calls"] for r in rows),
            "tokens_by_source": dict(carried.most_common()),
            "calls": dict(calls.most_common()),
            "sessions": rows,
        }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run profile", description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--sessions", action="store_true", help="also each session")
    args = parser.parse_args(argv)
    found = profile(args.work)
    if not args.sessions:
        for cell in found.values():
            del cell["sessions"]
    print(json.dumps(found, indent=1, ensure_ascii=False))
    return 0
