"""Helpers shared by the two drivers (must import neither SDK major)."""

import contextlib
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
SERVER = str(HERE / "server.py")
# The server always runs in the v2 environment, whichever client drives it.
SERVER_PYTHON = str(
    HERE / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
)


class Results:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def check(self, combo: str, name: str, passed: bool, detail: object = "") -> None:
        verdict = "PASS" if passed else "FAIL"
        self.rows.append(
            {"combo": combo, "check": name, "verdict": verdict, "detail": str(detail)[:300]}
        )
        print(f"{verdict}  {combo:<13} {name}  {str(detail)[:150]}", flush=True)

    def gap(self, combo: str, name: str, present: bool, detail: object = "") -> None:
        """A known SDK gap: reported, but it does not fail the run."""
        verdict = "PASS" if present else "GAP"
        row = {"combo": combo, "check": name, "verdict": verdict, "detail": str(detail)[:300]}
        self.rows.append(row)
        print(f"{verdict:<4}  {combo:<13} {name}  {row['detail'][:150]}", flush=True)

    def save(self, name: str) -> int:
        cache = HERE / ".cache"
        cache.mkdir(exist_ok=True)
        text = json.dumps(self.rows, ensure_ascii=False, indent=2)
        (cache / name).write_text(text + "\n", encoding="utf-8")
        failed = sum(r["verdict"] == "FAIL" for r in self.rows)
        gaps = sum(r["verdict"] == "GAP" for r in self.rows)
        print(f"{len(self.rows)} checks, {failed} failed, {gaps} known gap(s)")
        return 1 if failed else 0


@contextlib.contextmanager
def http_server(*args: str):
    """Run server.py over streamable HTTP on a free loopback port and yield its URL."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    proc = subprocess.Popen(
        [SERVER_PYTHON, SERVER, "--transport", "http", "--port", str(port), *args]
    )
    try:
        deadline = time.monotonic() + 15
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                if time.monotonic() > deadline or proc.poll() is not None:
                    raise RuntimeError("HTTP server did not start") from None
                time.sleep(0.05)
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        proc.terminate()
        proc.wait(10)
