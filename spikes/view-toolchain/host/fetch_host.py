"""Fetch and build the ext-apps basic host (the MCP Apps reference host) into .cache and _build.

Needs git, Node and network. It takes `examples/basic-host` out of the npm workspace, so only
that example's dependencies are installed.
"""

import shutil
import subprocess
from pathlib import Path

TAG = "v2.1.0"
COMMIT = "ea3e9d0e624a20bc1c51310292f09d9b8ed17161"
CACHE = Path(__file__).resolve().parent.parent / ".cache"
SOURCE = CACHE / "ext-apps"
# Not under .cache: the host's `sendFile` answers 404 for a path with a dot folder.
HOST = Path(__file__).resolve().parent / "_build" / "basic-host"


def run(*args: str, cwd: Path = CACHE, **env: str) -> str:
    import os

    done = subprocess.run(
        args,
        cwd=cwd,
        env=os.environ | {"npm_config_cache": str(CACHE / "npm")} | env,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout


def main() -> None:
    CACHE.mkdir(exist_ok=True)
    if not SOURCE.exists():
        url = "https://github.com/modelcontextprotocol/ext-apps"
        run("git", "clone", "-q", "--depth", "1", "--branch", TAG, url, str(SOURCE))
    head = run("git", "rev-parse", "HEAD", cwd=SOURCE).strip()
    if head != COMMIT:
        raise SystemExit(f"ext-apps is at {head}, expected {COMMIT}")
    if not HOST.exists():
        shutil.copytree(SOURCE / "examples" / "basic-host", HOST)
    if not (HOST / "node_modules").exists():
        run("npm", "install", "--no-audit", "--no-fund", "--legacy-peer-deps", cwd=HOST)
    vite = str(HOST / "node_modules" / ".bin" / "vite")
    for page in ("index.html", "sandbox.html"):
        run(vite, "build", cwd=HOST, INPUT=page)
    print(f"built {HOST / 'dist'}")


if __name__ == "__main__":
    main()
