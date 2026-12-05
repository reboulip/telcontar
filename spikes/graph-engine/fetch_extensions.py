"""Get the native engine extensions into ``.cache/ext``: the "build time" vendoring step.

Neither engine ships full-text search or its graph extension in its wheel. This script is the
only part of the spike that downloads anything; every other script loads the local files.

An extension that the vendor does not publish for this machine is recorded as missing, not
fetched: LadybugDB publishes none for Windows ARM64 (``win_arm64``), up to 0.23.1 at least.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
import urllib.error
import urllib.request
from importlib.metadata import version
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXT_DIR = HERE / ".cache" / "ext"


def path_of(relative: str) -> Path:
    return EXT_DIR / relative


def _describe(target: Path, url: str) -> dict:
    data = target.read_bytes()
    return {"url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def machine() -> str:
    """``amd64`` or ``arm64``, whatever spelling the operating system uses."""
    name = platform.machine().lower()
    if name in ("x86_64", "amd64"):
        return "amd64"
    if name in ("arm64", "aarch64"):
        return "arm64"
    raise SystemExit(f"unsupported machine for this spike: {platform.machine()}")


def _fetch_ladybug() -> dict:
    """Plain files, loaded later with ``LOAD EXTENSION '<path>'``."""
    base = f"https://extension.ladybugdb.com/v{version('ladybug')}"
    system = f"{'win' if sys.platform == 'win32' else 'linux'}_{machine()}"
    report = {}
    for name in ("fts", "algo", "vector"):
        file = f"lib{name}.lbug_extension"
        url = f"{base}/{system}/{name}/{file}"
        target = path_of(f"ladybug/{file}")
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            request = urllib.request.Request(url, headers={"User-Agent": "poc-graph-engine"})
            try:
                with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310
                    target.write_bytes(response.read())
            except urllib.error.HTTPError as error:
                report[f"ladybug/{file}"] = {"url": url, "missing": f"HTTP {error.code}"}
                continue
        report[f"ladybug/{file}"] = _describe(target, url)
    return report


def _fetch_duckdb() -> dict:
    """DuckDB checks a community extension only from its extension directory (file + .info).

    Loading the downloaded file by path fails the signature check, so the build step lets DuckDB
    fill a directory that the application would then ship.
    """
    import duckdb

    directory = path_of("duckdb")
    connection = duckdb.connect(config={"extension_directory": str(directory)})
    missing = {}
    for statement in ("INSTALL duckpgq FROM community", "INSTALL fts"):
        try:
            connection.execute(statement)
        except duckdb.Error as error:
            missing[f"duckdb: {statement}"] = {"missing": str(error)[:300]}
    connection.close()
    source = "INSTALL (community-extensions.duckdb.org, extensions.duckdb.org)"
    return missing | {
        f"duckdb/{p.name}": _describe(p, source)
        for p in sorted(directory.rglob("*.duckdb_extension"))
    }


def fetch() -> dict:
    machine()
    return _fetch_ladybug() | _fetch_duckdb()


if __name__ == "__main__":
    print(json.dumps(fetch(), indent=2))
