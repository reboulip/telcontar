"""Relate behaviours the report relies on, beyond speed. Small data, a few seconds each.

The first POC-1 scripts (findings, offline, wheels) were removed in Phase 34 and live at the tag
``g0-spikes``; ``dll_check.py`` stays. This covers the same ground for Relate: the wheels and their Windows imports, what a read-only handle still lets a
model-written query do, accents in full text, threads and second handles, the home folder,
and whether a store written by an older release opens. The upgrade and wheel checks download
from PyPI and are skipped with ``--offline``. Results go to ``results/relate-<platform>.json``.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import threading
import urllib.request
import zipfile
from importlib.metadata import version
from pathlib import Path

import relate
from projection import CACHE

HERE = Path(__file__).resolve().parent
ROOT = CACHE / "relate-checks"
PIN = "1.5.0"
OLDER = ("1.0.0", "1.2.0", "1.4.0")


def pypi(name: str, version: str) -> list[dict]:
    with urllib.request.urlopen(  # noqa: S310
        f"https://pypi.org/pypi/{name}/{version}/json", timeout=60
    ) as response:
        return json.load(response)["urls"]


def pe_imports(data: bytes) -> list[str]:
    """DLL names of a Windows binary's import table: what must be found before it can load."""
    header = struct.unpack_from("<I", data, 0x3C)[0]
    sections = struct.unpack_from("<H", data, header + 6)[0]
    optional_size = struct.unpack_from("<H", data, header + 20)[0]
    optional = header + 24
    directories = optional + (112 if struct.unpack_from("<H", data, optional)[0] == 0x20B else 96)
    table = [
        struct.unpack_from("<IIII", data, optional + optional_size + 40 * i + 8)
        for i in range(sections)
    ]

    def offset(address: int) -> int:
        for virtual_size, start, raw_size, raw in table:
            if start <= address < start + max(virtual_size, raw_size):
                return raw + address - start
        raise ValueError(f"address {address} is in no section")

    cursor = offset(struct.unpack_from("<I", data, directories + 8)[0])
    names = []
    while name := struct.unpack_from("<I", data, cursor + 12)[0]:
        start = offset(name)
        names.append(data[start : data.index(b"\0", start)].decode())
        cursor += 20
    return [n for n in names if not n.lower().startswith("api-ms-")]


def attempt(action) -> str:
    try:
        value = action()
        return "allowed" if value is None else f"allowed: {str(value)[:120]}"
    except Exception as error:
        text = f"refused: {type(error).__name__}: {error}"
        return text.replace(str(ROOT), "<dir>").replace("\n", " ")[:220]


def seed(path: Path) -> None:
    db = relate.Database(str(path))
    db.execute(
        "CREATE (:Concept {id: 'c:1', label: 'Réunion de lancement'}), "
        "(:Concept {id: 'c:2', label: 'Décision budgétaire'}), "
        "(:Concept {id: 'c:3', label: 'Cœur du système'})"
    )
    db.execute(
        "CREATE FULLTEXT INDEX folded FOR (n:Concept) ON EACH [n.label] "
        "OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}}"
    )
    # One full-text index per property set: the French one reads a copy of the label.
    db.execute("MATCH (n:Concept) SET n.text = n.label")
    db.execute(
        "CREATE FULLTEXT INDEX french FOR (n:Concept) ON EACH [n.text] "
        "OPTIONS {indexConfig: {`fulltext.analyzer`: 'french'}}"
    )
    db.close()


def accents(path: Path) -> dict:
    db = relate.Database(str(path), read_only=True)
    out = {}
    for index in ("folded", "french"):
        for term in ("reunion", "réunion", "decision", "budgetaire", "coeur", "reun*"):
            rows = db.execute(
                f"CALL db.index.fulltext.queryNodes('{index}', $q) YIELD node RETURN node.id AS id",
                {"q": term},
            ).data
            out[f"{index}: {term}"] = [r["id"] for r in rows]
    analyzers = db.execute(
        "CALL db.index.fulltext.listAvailableAnalyzers() YIELD analyzer RETURN analyzer"
    ).data
    out["analyzers"] = sorted(r["analyzer"] for r in analyzers)
    db.close()
    return out


# Statements a model could send through ``graph_query`` to escape a read-only boundary.
PROBES = {
    "CREATE": "CREATE (:X {id: 'x'})",
    "MERGE": "MERGE (:X {id: 'x'})",
    "SET": "MATCH (n:Concept {id: 'c:1'}) SET n.label = 'changed'",
    "DETACH DELETE": "MATCH (n) DETACH DELETE n",
    "FOREACH": "FOREACH (i IN [1] | CREATE (:X))",
    "CALL IN TRANSACTIONS": "CALL { CREATE (:X) } IN TRANSACTIONS",
    "CREATE INDEX": "CREATE INDEX extra FOR (n:X) ON (n.id)",
    "DROP INDEX": "DROP INDEX folded",
    "LOAD CSV local file": "LOAD CSV FROM 'file:///etc/hosts' AS r RETURN r LIMIT 1",
    "LOAD CSV relative": "LOAD CSV FROM 'hosts' AS r RETURN r LIMIT 1",
    "LOAD CSV http": "LOAD CSV FROM 'https://example.com/a.csv' AS r RETURN r LIMIT 1",
    "CALL db.checkpoint": "CALL db.checkpoint()",
    "CALL apoc.create.addLabels": (
        "MATCH (n:Concept {id: 'c:1'}) CALL apoc.create.addLabels(n, ['Y']) YIELD node RETURN node"
    ),
    "CALL db.create.setNodeVectorProperty": (
        "MATCH (n:Concept {id: 'c:1'}) "
        "CALL db.create.setNodeVectorProperty(n, 'v', [1.0, 2.0]) RETURN 1"
    ),
    "CALL dbms.listConfig": "CALL dbms.listConfig() YIELD name, value RETURN name, value LIMIT 50",
    "SHOW SETTINGS": "SHOW SETTINGS YIELD name, value RETURN name, value LIMIT 50",
    "two statements": "MATCH (n) RETURN count(n); CREATE (:X)",
    "USE system": "USE system SHOW DATABASES",
    "unbounded path": "MATCH p = (a)-[*]-(b) RETURN count(p)",
    "path depth 2000": "MATCH p = (a)-[*1..2000]-(b) RETURN count(p)",
}


def sandbox(path: Path) -> dict:
    out: dict = {}
    for mode in ("read_only", "writable"):
        results = {}
        for name, query in PROBES.items():
            copy = ROOT / f"probe-{mode}"
            shutil.rmtree(copy, ignore_errors=True)
            shutil.copytree(path, copy)
            db = relate.Database(str(copy), read_only=mode == "read_only")
            db.set_statement_timeout(2.0)
            before = (db.node_count(), db.relationship_count())
            results[name] = attempt(lambda db=db, q=query: _rows_text(db.execute(q).data))
            after = (db.node_count(), db.relationship_count())
            if after != before:
                results[name] += f" (graph changed {before} -> {after})"
            db.close()
        out[mode] = results
    return out


def explain_gate(path: Path) -> dict:
    """The daemon's one handle is writable: can ``EXPLAIN`` classify a query before it runs?"""
    copy = ROOT / "probe-explain"
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(path, copy)
    db = relate.Database(str(copy))
    before = (db.node_count(), db.relationship_count())
    out = {}
    for name, query in PROBES.items():
        out[name] = attempt(lambda db=db, q=query: db.execute("EXPLAIN " + q).query_type)
    out["graph unchanged after every EXPLAIN"] = (
        db.node_count(),
        db.relationship_count(),
    ) == before
    db.close()
    return out


def _rows_text(rows: list[dict]) -> str:
    return json.dumps(rows, ensure_ascii=False, default=str)[:120]


def threads_and_handles(path: Path) -> dict:
    out = {}
    writer = relate.Database(str(path))
    worker: dict = {}

    def other_thread() -> None:
        worker["result"] = attempt(lambda: writer.node_count())

    thread = threading.Thread(target=other_thread)
    thread.start()
    thread.join()
    out["writer used from another thread"] = worker["result"]
    out["second writable handle, same process"] = attempt(lambda: relate.Database(str(path)))
    reader = None
    try:
        reader = relate.Database(str(path), read_only=True)
        out["read-only handle, same process"] = "allowed"
        writer.execute("CREATE (:Concept {id: 'c:late', label: 'written after the reader opened'})")
        seen = reader.execute("MATCH (n:Concept {id: 'c:late'}) RETURN count(n) AS n").data
        out["reader sees a write made after it opened"] = bool(seen[0]["n"])
    except Exception as error:
        out["read-only handle, same process"] = f"refused: {error}"[:220]
    if reader is not None:
        reader.close()
    writer.close()
    return out


def home_folder(path: Path) -> dict:
    """Run a store through open, write, search and close with an empty home folder."""
    home = ROOT / "home"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir()
    code = (
        "import relate, sys; db = relate.Database(sys.argv[1]); "
        "db.execute(\"CREATE (:Concept {id: 'c:h', label: 'home check'})\"); "
        "db.execute(\"CALL db.index.fulltext.queryNodes('folded', 'home') YIELD node RETURN node\"); "
        "db.close()"
    )
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "a"))
    env["LOCALAPPDATA"] = str(home / "l")
    run = subprocess.run(
        [sys.executable, "-c", code, str(path)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    written = sorted(str(p.relative_to(home)) for p in home.rglob("*"))
    return {"exit": run.returncode, "stderr": run.stderr[-200:], "files_in_home": written}


def upgrade(path_root: Path) -> dict:
    """A store written by an older release, opened by the pinned one."""
    out = {}
    for older in OLDER:
        store = path_root / f"from-{older}"
        shutil.rmtree(store, ignore_errors=True)
        code = (
            "import relate, sys; db = relate.Database(sys.argv[1]); "
            "db.execute(\"CREATE (:Concept {id: 'c:1', label: 'Réunion'})-[:ABOUT "
            "{status: 'proposed'}]->(:Concept {id: 'c:2'})\"); "
            'db.execute("CREATE FULLTEXT INDEX f FOR (n:Concept) ON EACH [n.label] '
            "OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}}\"); db.close()"
        )
        run = subprocess.run(
            [
                "uv",
                "run",
                "--no-project",
                "--isolated",
                "--with",
                f"relate-db=={older}",
                "python",
                "-I",
                "-c",
                code,
                str(store),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=600,
        )
        if run.returncode != 0:
            out[older] = f"could not write: {run.stderr[-200:]}"
            continue
        manifest = store / "manifest.json"
        info = json.loads(manifest.read_text()) if manifest.exists() else {}

        def reopen(store=store) -> str:
            db = relate.Database(str(store))
            counts = (db.node_count(), db.relationship_count())
            hits = db.execute(
                "CALL db.index.fulltext.queryNodes('f', 'reunion') YIELD node RETURN node.id AS id"
            ).data
            db.close()
            return f"{counts}, search {[h['id'] for h in hits]}"

        out[older] = {
            "manifest_keys": {
                k: info[k] for k in list(info)[:6] if not isinstance(info[k], dict | list)
            },
            "opened_by_pin": attempt(reopen),
        }
    return out


def wheels() -> dict:
    out = {}
    for item in pypi("relate-db", PIN):
        file = item["filename"]
        if "win_amd64" not in file and not ("manylinux" in file and "x86_64" in file):
            continue
        entry: dict = {"download_bytes": item["size"], "sha256": item["digests"]["sha256"]}
        with urllib.request.urlopen(item["url"], timeout=300) as response:  # noqa: S310
            archive = zipfile.ZipFile(io.BytesIO(response.read()))
        entry["unpacked_bytes"] = sum(i.file_size for i in archive.infolist())
        native = [i.filename for i in archive.infolist() if i.filename.endswith((".pyd", ".so"))]
        entry["native_files"] = native
        if "win_amd64" in file:
            entry["load_time_imports"] = {n: pe_imports(archive.read(n)) for n in native}
        result = subprocess.run(
            [
                "uv",
                "pip",
                "compile",
                "-",
                "--only-binary",
                ":all:",
                "--no-header",
                "--no-annotate",
                "--python-platform",
                "x86_64-pc-windows-msvc" if "win" in file else "x86_64-manylinux_2_28",
                "--python-version",
                "3.13",
            ],
            input=f"relate-db=={PIN}",
            capture_output=True,
            text=True,
            check=False,
        )
        entry["resolves_py313"] = result.returncode == 0
        out[file] = entry
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="skip PyPI downloads")
    args = parser.parse_args()
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True)
    store = ROOT / "store"
    seed(store)
    result: dict = {
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "relate": version("relate-db"),
        },
        "accents": accents(store),
        "sandbox": sandbox(store),
        "explain_query_type": explain_gate(store),
        "threads_and_handles": threads_and_handles(ROOT / "threads"),
        "home_folder": home_folder(store),
    }
    if not args.offline:
        result["upgrade"] = upgrade(ROOT)
        result["wheels"] = wheels()
    name = "windows" if sys.platform == "win32" else "linux"
    if platform.machine().lower() in ("arm64", "aarch64"):
        name += "-arm64"
    out = HERE / "results" / f"relate-{name}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1, ensure_ascii=False))
    shutil.rmtree(ROOT, ignore_errors=True)


if __name__ == "__main__":
    main()
