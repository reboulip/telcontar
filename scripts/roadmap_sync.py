"""Compare ROADMAP.md with the user's roadmap page (a private Claude artifact).

Usage: python scripts/roadmap_sync.py <items.jsonl> <choices.jsonl> <comments.jsonl> [--out DIR]

The three files are the page's collections, saved by ``db_list`` with ``as_file``. The file owns the
text, the type, the phase and "done"; the page owns the decisions, the order and the comments. The
script changes neither: it prints what to carry over, and writes to DIR one JSON document per card that
is behind the file, with ``files.json``, the list to give to ``db_write_files``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ITEM = re.compile(r"^- (?:\[(?P<box>[ x])\] )?(?P<label>[A-Z]{2,}\d+[a-z]?) · (?P<text>.+)$")
PHASE = re.compile(r"^## Phase (\d+)\b")
TYPES = ("ergonomics", "performance", "analysis", "windows", "integrations", "quality")

Doc = dict[str, Any]


def parse(roadmap: str) -> dict[str, Doc]:
    """The items of ROADMAP.md by label, with the fields of a card that the file owns."""
    items: dict[str, Doc] = {}
    phase = kind = None
    for line in roadmap.splitlines():
        if line.startswith("## "):
            found = PHASE.match(line)
            phase, kind = (int(found[1]) if found else None), None
        elif line.startswith("### "):
            word = line[4:].split(",")[0].split()[0].lower()
            kind = word if word in TYPES else None
        elif match := ITEM.match(line):
            label, text = match["label"], match["text"].strip()
            if label in items:
                raise SystemExit(f"{label} is twice in ROADMAP.md")
            issue = re.search(r"\[#(\d+)\]", text)
            items[label] = {
                "tech": re.sub(r"\s*\[(?:#\d+|gate)\]", "", text),
                "phase": phase,
                "done": match["box"] == "x",
                "gate": "[gate]" in text,
                "issue": int(issue[1]) if issue else None,
                **({"type": kind} if kind else {}),
            }
    return items


def load(path: Path) -> dict[str, Doc]:
    rows = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    return {row["id"]: row for row in rows}


def compare(
    file: dict[str, Doc], items: dict[str, Doc], choices: dict[str, Doc], comments: dict[str, Doc]
) -> tuple[list[str], dict[str, Doc]]:
    """What a person's page says that the file does not, and the cards that are behind the file."""
    said: list[str] = []
    behind: dict[str, Doc] = {}
    seen = {row["data"].get("label") for row in items.values()}
    names = {key: row["data"].get("label") or key for key, row in items.items()}
    for key, row in items.items():
        card, choice = row["data"], choices.get(key, {}).get("data", {})
        label = card.get("label")
        if not label:
            said.append(
                f"NEW IDEA {key}: {card.get('title') or ''} | {card.get('note') or card.get('gain')}"
            )
        elif label in file:
            late = {
                field: value
                for field, value in file[label].items()
                if (card.get(field) or None) != (value or None)
            }
            if late:
                behind[key] = late
        elif card.get("applied") != "drop":
            said.append(f"PAGE ONLY {label}: not in ROADMAP.md")
        decision = choice.get("decision") or ""
        if decision != (card.get("applied") or ""):
            why = f" | reason: {choice['reason']}" if choice.get("reason") else ""
            rank = f" | rank {choice.get('rank')}" if decision == "next" else ""
            said.append(
                f"DECISION {names[key]}: {card.get('applied') or 'none'} -> {decision or 'none'}{rank}{why}"
            )
        if choice.get("type") and choice["type"] != card.get("type"):
            said.append(f"TYPE {names[key]}: {card.get('type') or 'none'} -> {choice['type']}")
    for key, row in sorted(comments.items(), key=lambda pair: pair[1]["data"].get("at", "")):
        note = row["data"]
        if note.get("by") == "user" and not note.get("seen"):
            about = names.get(note.get("item", ""), note.get("item"))
            said.append(f"COMMENT {key} (version {row['version']}) on {about}: {note.get('text')}")
    said += [f"FILE ONLY {label}: no card on the page" for label in file if label not in seen]
    chosen = [
        (choice["data"].get("rank") or 0, names[key])
        for key, choice in choices.items()
        if key in names and choice["data"].get("decision") == "next"
    ]
    if chosen:
        said.append(
            "NEXT SPRINT, in the user's order: " + ", ".join(name for _, name in sorted(chosen))
        )
    return said, behind


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("exports", nargs=3, type=Path, metavar="JSONL")
    parser.add_argument("--out", type=Path, default=ROOT / ".claude" / "tmp" / "roadmap-sync")
    args = parser.parse_args()
    items, choices, comments = map(load, args.exports)
    file = parse((ROOT / "ROADMAP.md").read_text(encoding="utf-8"))
    said, behind = compare(file, items, choices, comments)
    print("\n".join(said) or "The page asks for nothing new.")
    if behind:
        args.out.mkdir(parents=True, exist_ok=True)
        files = []
        for key, late in behind.items():
            target = args.out / f"{key}.json"
            target.write_text(json.dumps(late, ensure_ascii=False), encoding="utf-8")
            version = items[key]["version"]
            files.append(
                {
                    "op": "merge",
                    "path": f"items/{key}",
                    "file_path": str(target),
                    "ifVersion": version,
                }
            )
        (args.out / "files.json").write_text(json.dumps(files, indent=1), encoding="utf-8")
        print(
            f"{len(behind)} cards are behind ROADMAP.md: give {args.out / 'files.json'} to db_write_files."
        )
    archive = (ROOT / "docs" / "ROADMAP-ARCHIVE.md").read_text(encoding="utf-8")
    used = [*file, *names_of(items), *re.findall(r"^- \[x\] (BL\d+) · ", archive, re.M)]
    print(f"Next free label: {next_label(used)}")


def names_of(items: dict[str, Doc]) -> list[str]:
    return [row["data"].get("label") or "" for row in items.values()]


def next_label(used: list[str]) -> str:
    """A label is never used twice, so ``used`` holds those of the archived phases too."""
    numbers = [int(n) for name in used if (n := name.removeprefix("BL")).isdigit()]
    return f"BL{max(numbers, default=0) + 1}"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    main()
