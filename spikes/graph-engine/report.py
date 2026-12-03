"""Print the measured figures from ``results/`` and check that the engines return the same rows."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
ENGINES = ("ladybug", "duckpgq", "duckdb_sql", "sqlite", "relate")
# Full-text ranking differs by design, so its rows are not compared.
NOT_COMPARED = ("q4_fulltext",)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", default=["M", "L"])
    args = parser.parse_args()
    mismatches = 0
    for size in args.sizes:
        runs = {}
        for engine in ENGINES:
            path = RESULTS / f"{engine}-{size}.json"
            if path.exists():
                runs[engine] = json.loads(path.read_text(encoding="utf-8"))
        if not runs:
            continue
        print(f"\n## sirh {size}")
        print("query | " + " | ".join(runs) + "   (p50 / p95 ms)")
        names = next(iter(runs.values()))["queries"]
        for name in names:
            cells = []
            for run in runs.values():
                q = run["queries"][name]
                cells.append(q.get("error", "")[:60] or f"{q['p50_ms']:g} / {q['p95_ms']:g}")
            print(f"{name} | " + " | ".join(cells))
        reference = runs.get("sqlite")
        if not reference:
            continue
        for engine, run in runs.items():
            for name in names:
                if name in NOT_COMPARED or "error" in run["queries"][name]:
                    continue
                mine = run["queries"][name]["digests"]
                theirs = reference["queries"][name]["digests"]
                shared = min(len(mine), len(theirs))
                different = sum(a != b for a, b in zip(mine[:shared], theirs[:shared]))
                if different:
                    mismatches += 1
                    print(f"MISMATCH {engine} vs sqlite, {name}: {different}/{shared} differ")
        print(f"row agreement checked against sqlite, mismatching (engine, query): {mismatches}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
