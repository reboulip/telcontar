"""Time from process spawn to the first MCP response over stdio (initialize), 20 runs."""

import json
import statistics
import subprocess
import sys
import time

from drive_common import HERE, SERVER, SERVER_PYTHON

RUNS = 20
LIMIT = 1.5
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "measure", "version": "0"},
    },
}


def once() -> float:
    start = time.perf_counter()
    proc = subprocess.Popen([SERVER_PYTHON, SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    proc.stdin.write((json.dumps(INITIALIZE) + "\n").encode())
    proc.stdin.flush()
    reply = json.loads(proc.stdout.readline())
    elapsed = time.perf_counter() - start
    assert reply["result"]["serverInfo"]["name"] == "tct-poc"
    proc.stdin.close()
    proc.wait(10)
    return elapsed


def main() -> int:
    times = sorted(once() for _ in range(RUNS))
    result = {
        "runs": RUNS,
        "min_s": round(times[0], 3),
        "median_s": round(statistics.median(times), 3),
        "p95_s": round(times[int(0.95 * RUNS) - 1], 3),
        "max_s": round(times[-1], 3),
        "limit_s": LIMIT,
        "pass": times[-1] < LIMIT,
    }
    (HERE / ".cache").mkdir(exist_ok=True)
    (HERE / ".cache" / "startup.json").write_text(json.dumps(result) + "\n", encoding="utf-8")
    print(json.dumps(result))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
