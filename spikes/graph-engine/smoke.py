"""Install smoke for CI (Windows and Linux): extensions, adapters on ``sirh`` S, concurrency.

Uses the committed ``sirh`` S ground truth, so no corpus has to be generated. Timings from
shared runners are indications, not the go/no-go figures.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from engines import ENGINES

HERE = Path(__file__).resolve().parent


def step(label: str, *args: str) -> bool:
    print(f"\n=== {label}", flush=True)
    run = subprocess.run([sys.executable, *args], cwd=HERE, check=False, timeout=1200)
    print(f"=== {label}: exit {run.returncode}", flush=True)
    return run.returncode == 0


def main() -> int:
    ok = {"dlls": step("Windows runtime DLLs", "dll_check.py")}
    ok["offline"] = step("offline and extension checks", "offline.py")
    ok["findings"] = step("engine behaviours", "findings.py")
    ok["relate"] = step("Relate behaviours", "relate_checks.py")
    for engine in ENGINES:
        ok[engine] = step(
            f"bench {engine} S",
            "bench.py",
            "--engine",
            engine,
            "--size",
            "S",
            "--quick",
            "--algorithms",
            "--incremental",
            "500",
        )
    ok["agreement"] = step("cross-engine agreement", "report.py", "--sizes", "S")
    ok["concurrency"] = step(
        "concurrency", "concurrency.py", "--size", "S", "--seconds", "5", "--rounds", "3"
    )
    print("\n" + json.dumps(ok))
    return 0 if all(ok.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
