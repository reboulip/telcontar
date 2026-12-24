"""Seeded mutations of a working copy, with the file-axis state each file must then get.

Used by the Phase 29-30 status tests: copy a corpus, let the product scan it, apply a mutation
set, scan again, compare. The states follow specs/document-state.md ("File axis", ADR-24)::

    uv run python -m benchmarks.corpusgen.mutate <corpus dir> <work tree> [--seed 1]

No case is ambiguous: a document is touched by one operation at most, and only documents whose
content is unique are moved, renamed, modified, deleted or copied.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import random
import re
import shutil
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from benchmarks.corpusgen.cache import (
    CACHE_DIR,
    FIXTURES_DIR,
    TRUTH_NAME,
    copy_tree,
    load_ground_truth,
    mtime_seconds,
)
from benchmarks.corpusgen.corpora import CORPORA
from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.pipeline import build_plan, render_bytes
from benchmarks.corpusgen.rng import rng_for

SETS: dict[str, dict[str, int]] = {
    "default": {"move": 5, "rename": 5, "modify": 5, "delete": 5, "copy": 4, "add": 4, "ignore": 1},
    "relocations": {"move": 12, "rename": 12, "copy": 8},
    "contents": {"modify": 12, "delete": 8, "add": 8},
}
IGNORE_FILE = ".tctignore"
# Folder names that mean the same thing literally and as a gitignore pattern.
_PLAIN_FOLDER = re.compile(r"[^*?\[\]!#\\]+[^*?\[\]!#\\ ]")


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _parent(path: str) -> str:
    return path.rpartition("/")[0]


def _join(folder: str, name: str) -> str:
    return f"{folder}/{name}" if folder else name


def _free(path: str, taken: set[str]) -> str:
    stem, dot, extension = path.rpartition(".")
    candidate, number = path, 1
    while candidate.casefold() in taken:
        number += 1
        candidate = f"{stem} ({number}){dot}{extension}"
    taken.add(candidate.casefold())
    return candidate


def _guard(tree: Path, force: bool) -> None:
    resolved = tree.resolve()
    for protected in (FIXTURES_DIR, CACHE_DIR):
        if not force and resolved.is_relative_to(protected.resolve()):
            raise ValueError(f"{tree} is inside {protected}: mutate a copy (or use --force)")


def _edit(spec: DocSpec, rng: random.Random) -> bytes:
    """The same document with one small, real change."""
    changed = copy.deepcopy(spec)
    note = f"Revision {rng.randrange(10**8):08d}."
    if changed.format == "png":
        changed.image_seed = f"{changed.image_seed}:{note}"
    elif changed.format == "csv":
        unit = changed.units[-1]
        unit.table.append([note, *[""] * (len(unit.table[0]) - 1)])
    else:
        changed.units[-1].paragraphs.append(note)
    return render_bytes(changed)


class _Mutation:
    def __init__(self, tree: Path, truth: dict, seed: int) -> None:
        self.tree, self.truth, self.seed = tree, truth, seed
        self.rng = rng_for(seed, truth["corpus"], "mutate")
        self.documents = {d["path"]: d for d in truth["documents"]}
        for path, document in self.documents.items():
            found = tree / path
            if not found.is_file() or _sha(found.read_bytes()) != document["content_id"]:
                raise ValueError(f"{tree} does not match the ground truth: {path}")
        self.states = {
            path: {"path": path, "state": "unchanged", "content_id": d["content_id"]}
            for path, d in self.documents.items()
        }
        self.taken = {p.casefold() for p in self.documents}
        self.taken |= {c["path"].casefold() for c in truth["clutter"]}
        self.operations: list[dict[str, str]] = []
        period_end = date.fromisoformat(truth["world"]["period"][1])
        self.later = f"{(period_end + timedelta(days=1)).isoformat()}T09:00:00Z"

    def write(self, path: str, data: bytes) -> None:
        target = self.tree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as handle:
            handle.write(data)
        seconds = mtime_seconds(self.later)
        os.utime(target, (seconds, seconds))

    def ignore(self) -> None:
        """Exclude one folder through ``.tctignore``."""
        counts = Counter(_parent(p) for p in self.documents)
        folders = sorted(
            f
            for f, n in counts.items()
            if f
            and 2 <= n <= 12
            and _PLAIN_FOLDER.fullmatch(f)
            and not any(other.startswith(f"{f}/") for other in counts)
        )
        folder = self.rng.choice(folders)
        target = self.tree / IGNORE_FILE
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(f"/{folder}/\n")
        for path, state in self.states.items():
            if path.startswith(f"{folder}/"):
                state["state"] = "ignored"
        self.operations.append({"op": "ignore", "path": f"/{folder}/"})

    def candidates(self) -> list[str]:
        contents = Counter(d["content_id"] for d in self.documents.values())
        return [
            p
            for p, d in self.documents.items()
            if contents[d["content_id"]] == 1 and self.states[p]["state"] == "unchanged"
        ]

    def relocate(self, op: str, path: str, destination: str) -> None:
        source, target = self.tree / path, self.tree / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError(target)
        os.rename(source, target)
        state = self.states.pop(path)
        self.states[destination] = {
            "path": destination,
            "state": "moved",
            "from": path,
            "content_id": state["content_id"],
        }
        self.operations.append({"op": op, "path": path, "to": destination})

    def apply(self, counts: dict[str, int]) -> None:
        if counts.get("ignore"):
            self.ignore()
        ignored = {_parent(p) for p, s in self.states.items() if s["state"] == "ignored"}
        folders = sorted({_parent(p) for p in self.documents} - ignored - {""})
        pool = self.candidates()
        self.rng.shuffle(pool)
        plan = build_plan(CORPORA[self.truth["corpus"]], self.truth["size"], self.truth["seed"])
        specs = {d.path: d for d in plan.docs}

        def take(op: str, editable: bool = False) -> list[str]:
            chosen = [p for p in pool if not editable or specs[p].raw is None]
            chosen = chosen[: counts.get(op, 0)]
            if len(chosen) < counts.get(op, 0):
                raise ValueError(f"not enough documents to {op}")
            for path in chosen:
                pool.remove(path)
            return chosen

        modified = take("modify", editable=True)  # first: it has the narrowest choice
        for path in take("move"):
            folder = self.rng.choice([f for f in folders if f != _parent(path)])
            name = path.rpartition("/")[2]
            self.relocate("move", path, _free(_join(folder, name), self.taken))
        for number, path in enumerate(take("rename"), start=1):
            stem, _, extension = path.rpartition("/")[2].rpartition(".")
            name = f"{stem[:60].rstrip(' .')} - renamed {number}.{extension}"
            self.relocate("rename", path, _free(_join(_parent(path), name), self.taken))
        for path in modified:
            data = _edit(specs[path], self.rng)
            if _sha(data) == self.documents[path]["content_id"]:
                raise ValueError(f"the edit did not change {path}")
            (self.tree / path).write_bytes(data)
            seconds = mtime_seconds(self.later)
            os.utime(self.tree / path, (seconds, seconds))
            self.states[path].update(state="modified", content_id=_sha(data))
            self.operations.append({"op": "modify", "path": path})
        for path in take("delete"):
            (self.tree / path).unlink()  # a test copy, never a user's file
            self.states[path]["state"] = "missing"
            self.operations.append({"op": "delete", "path": path})
        for number, path in enumerate(take("copy"), start=1):
            name = path.rpartition("/")[2]
            folder = self.rng.choice(folders)
            destination = _free(_join(folder, f"Copy {number} - {name[-70:]}"), self.taken)
            (self.tree / destination).parent.mkdir(parents=True, exist_ok=True)
            if (self.tree / destination).exists():
                raise FileExistsError(destination)
            shutil.copy2(self.tree / path, self.tree / destination)
            content = self.states[path]["content_id"]
            self.states[destination] = {"path": destination, "state": "new", "content_id": content}
            self.operations.append({"op": "copy", "path": path, "to": destination})
        self.add(counts.get("add", 0), folders)

    def add(self, count: int, folders: list[str]) -> None:
        if not count:
            return
        corpus = CORPORA[self.truth["corpus"]]
        world = corpus.build_world(self.truth["seed"])
        for spec in corpus.base_documents(world, 1_000_000 + self.seed, "mut", count):
            data = render_bytes(spec)
            folder = self.rng.choice(folders)
            path = _free(_join(folder, spec.path.rpartition("/")[2]), self.taken)
            self.write(path, data)
            self.states[path] = {"path": path, "state": "new", "content_id": _sha(data)}
            self.operations.append({"op": "add", "path": path})

    def expected(self) -> list[dict]:
        live = Counter(
            s["content_id"]
            for s in self.states.values()
            if s["state"] not in ("missing", "ignored")
        )
        for state in self.states.values():
            on_disk = state["state"] not in ("missing", "ignored")
            state["duplicate"] = on_disk and live[state["content_id"]] > 1
        return [self.states[path] for path in sorted(self.states)]


def apply_mutations(
    tree: Path, source: Path, seed: int = 1, mutation_set: str = "default", *, force: bool = False
) -> dict:
    """Mutate ``tree``, an untouched working copy of the corpus at ``source``, in place.

    Returns the expected states. ``tree`` may hold folders the product added (``.tct/``).
    Clutter files and ``.tctignore`` itself are listed in ``not_asserted``.
    """
    tree = Path(tree)
    _guard(tree, force)
    truth_file = Path(source) / TRUTH_NAME
    truth = load_ground_truth(truth_file)
    mutation = _Mutation(tree, truth, seed)
    counts = SETS[mutation_set]
    mutation.apply(counts)
    not_asserted = [c["path"] for c in truth["clutter"]]
    if counts.get("ignore"):
        not_asserted.append(IGNORE_FILE)
    return {
        "base": {
            "corpus": truth["corpus"],
            "size": truth["size"],
            "seed": truth["seed"],
            "ground_truth_sha256": _sha(truth_file.read_bytes()),
        },
        "mutation_seed": seed,
        "set": mutation_set,
        "operations": mutation.operations,
        "states": mutation.expected(),
        "not_asserted": sorted(not_asserted),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.corpusgen.mutate", description=__doc__)
    parser.add_argument("source", type=Path, help="corpus directory (with its ground truth)")
    parser.add_argument("tree", type=Path, help="working copy; created from the corpus if absent")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--set", dest="mutation_set", default="default", choices=sorted(SETS))
    parser.add_argument("--out", type=Path, help="default: <tree>.expected_states.json")
    parser.add_argument("--force", action="store_true", help="allow a tree inside the corpora")
    args = parser.parse_args(argv)
    out = args.out or args.tree.with_name(f"{args.tree.name}.expected_states.json")
    _guard(args.tree, args.force)
    _guard(out, args.force)
    if out.exists():
        parser.error(f"{out} exists already")
    if not args.tree.exists():
        copy_tree(args.source, args.tree)
    expected = apply_mutations(
        args.tree, args.source, args.seed, args.mutation_set, force=args.force
    )
    out.write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{out}: {len(expected['operations'])} operations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
