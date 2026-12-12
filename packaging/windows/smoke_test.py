"""Smoke-test a frozen tct build: ``python smoke_test.py dist/telcontar``.

Checks what a unit test cannot: that the bundle starts, reports its version, and runs a
real ``init`` and ``scan`` on a small folder. Exits non-zero on any failure. The MCP
handshake check comes back with ``tct mcp`` (Phase 31, AF3).
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def _run(exe: Path, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    out = subprocess.run(
        [str(exe), *args], capture_output=True, text=True, timeout=180, env=env, check=False
    )
    if out.returncode != 0:
        sys.exit(
            f"FAIL: tct {' '.join(args)} exited {out.returncode}: {out.stdout!r} {out.stderr!r}"
        )
    return out


def main() -> None:
    bundle = Path(sys.argv[1]).resolve()
    exe = bundle / ("tct.exe" if sys.platform == "win32" else "tct")
    if not exe.is_file():
        sys.exit(f"FAIL: {exe} not found")

    # shortcut: the daemon may still be exiting when the folder goes; ignore that, never fail on it
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        base = root / "base"
        base.mkdir()
        (base / "note.txt").write_text("hello from the smoke test\n", encoding="utf-8")
        env = {**os.environ, "TCT_HOME": str(root / "home")}

        out = _run(exe, "--version", env=env)
        if not out.stdout.startswith("tct "):
            sys.exit(f"FAIL: unexpected --version output {out.stdout!r}")
        print(f"ok: {out.stdout.strip()}")

        _run(exe, "init", str(base), "--json", env=env)
        _run(exe, "scan", "--kb", str(base), "--json", env=env)
        status = json.loads(_run(exe, "status", "--kb", str(base), "--json", env=env).stdout)
        if not status:
            sys.exit("FAIL: empty status")
        print("ok: init, scan and status")
        _run(exe, "rebuild", "--graph", "--kb", str(base), env=env)  # imports the graph engine
        print("ok: rebuild --graph")
        _run(exe, "daemon", "--stop", env=env)  # it holds daemon.lock, so the folder cannot go


if __name__ == "__main__":
    main()
