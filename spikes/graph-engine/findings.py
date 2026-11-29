"""Reproduce the behaviours the report relies on, beyond speed. Small data, a few seconds each.

Needs the extensions (``offline.py`` or ``fetch_extensions.py`` first). The upgrade check
installs older ``ladybug`` releases with ``uv`` and is skipped without ``--upgrade``.
Results go to ``results/findings-<platform>.json``.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import ladybug as lb
from fetch_extensions import path_of
from projection import CACHE

HERE = Path(__file__).resolve().parent
ROOT = CACHE / "findings"
POOL = 128 * 1024 * 1024
OLDER = ("0.17.1", "0.21.2", "0.22.3")


def rows(connection, query: str, params: dict | None = None) -> list:
    result = connection.execute(query, params or {})
    result = result[0] if isinstance(result, list) else result
    out = []
    while result.has_next():
        out.append(result.get_next())
    return out


def attempt(action) -> str:
    try:
        action()
        return "allowed"
    except Exception as error:
        return f"refused: {error}".replace(str(ROOT), "<dir>").replace("\n", " ")[:200]


def database(name: str, read_only: bool = False) -> lb.Connection:
    return lb.Connection(lb.Database(str(ROOT / name), buffer_pool_size=POOL, read_only=read_only))


def csv_dialect() -> dict:
    """Quoted values that start after the sampled lines, with a NULL last column."""
    quoted = json.dumps([{"fragment": "frag:1", "quote": None}])
    staged = ROOT / "late-quotes.csv"
    with staged.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        for i in range(320):
            writer.writerow(["a", "b", None if i < 300 else quoted, None, "proposed", None])
    out = {"written": [quoted, None, "proposed", None]}
    options = {
        "escape_only": "HEADER=false, ESCAPE='\"'",
        "full_dialect": "HEADER=false, AUTO_DETECT=false, DELIM=',', QUOTE='\"', ESCAPE='\"'",
    }
    for name, option in options.items():
        c = database(f"csv-{name}")
        c.execute("CREATE NODE TABLE N(id STRING PRIMARY KEY)")
        c.execute(
            "CREATE REL TABLE R(FROM N TO N, evidence STRING, valid_from STRING, "
            "status STRING, role STRING)"
        )
        c.execute("CREATE (:N {id: 'a'})")
        c.execute("CREATE (:N {id: 'b'})")
        try:
            c.execute(f"COPY R FROM '{staged.as_posix()}' ({option})")
            out[name] = rows(
                c,
                "MATCH ()-[r:R]->() WHERE r.evidence IS NOT NULL "
                "RETURN r.evidence, r.valid_from, r.status, r.role LIMIT 1",
            )[0]
        except Exception as error:
            out[name] = f"load error: {error}"[:200]
    return out


def read_only_surface() -> dict:
    """What a read-only ``Database`` still lets a Cypher string do."""
    (ROOT / "outside.csv").write_text("secret,42\n", encoding="utf-8")
    writer = lb.Database(str(ROOT / "ro"), buffer_pool_size=POOL)
    c = lb.Connection(writer)
    c.execute("CREATE NODE TABLE N(id STRING PRIMARY KEY)")
    c.execute("CREATE (:N {id: 'a'})")
    c.close()
    writer.close()
    c = database("ro", read_only=True)
    base = ROOT.as_posix()
    extension = path_of("ladybug/libvector.lbug_extension").as_posix()
    statements = {
        "read another file (LOAD FROM)": f"LOAD FROM '{base}/outside.csv' (HEADER=false) RETURN *",
        "write a file (COPY TO)": f"COPY (MATCH (n:N) RETURN n.id) TO '{base}/written.csv'",
        "write a directory (EXPORT DATABASE)": f"EXPORT DATABASE '{base}/exported'",
        "load a native library by path (LOAD EXTENSION)": f"LOAD EXTENSION '{extension}'",
        "change settings (CALL threads)": "CALL threads=8",
        "two statements in one string": "RETURN 1; RETURN 2",
        "graph write (CREATE)": "CREATE (:N {id: 'b'})",
        "schema write (DROP)": "DROP TABLE N",
    }
    return {name: attempt(lambda q=query: c.execute(q)) for name, query in statements.items()}


def accents() -> dict:
    c = database("accents")
    c.execute(f"LOAD EXTENSION '{path_of('ladybug/libfts.lbug_extension').as_posix()}'")
    c.execute("CREATE NODE TABLE P(id INT64 PRIMARY KEY, label STRING)")
    for i, text in enumerate(("réunion de pilotage", "les salariés", "décision arrêtée")):
        c.execute("CREATE (:P {id: $i, label: $t})", {"i": i, "t": text})
    c.execute("CALL CREATE_FTS_INDEX('P', 'i', ['label'], stemmer := 'french')")
    query = "CALL QUERY_FTS_INDEX('P', 'i', $q) RETURN node.id"
    return {
        word: len(rows(c, query, {"q": word}))
        for word in ("réunion", "reunion", "salariés", "salaries", "décision", "decision")
    }


def export_schema_limit() -> dict:
    out = {}
    for name, pairs in (
        ("one node pair", "FROM A TO B"),
        ("two pairs", "FROM A TO B, FROM B TO B"),
    ):
        c = database(f"export-{len(pairs)}")
        c.execute("CREATE NODE TABLE A(id STRING PRIMARY KEY)")
        c.execute("CREATE NODE TABLE B(id STRING PRIMARY KEY)")
        c.execute(f"CREATE REL TABLE R({pairs})")
        target = (ROOT / f"exported-{len(pairs)}").as_posix()
        out[name] = attempt(lambda c=c, t=target: c.execute(f"EXPORT DATABASE '{t}'"))
    return out


def duckpgq_limits() -> dict:
    c = duckdb.connect(config={"extension_directory": str(path_of("duckdb"))})
    c.execute("LOAD duckpgq")
    c.execute("SET active_grammar_extensions = ['duckpgq']")
    c.execute("CREATE TABLE n(id VARCHAR PRIMARY KEY)")
    c.execute("CREATE TABLE e(src VARCHAR, dst VARCHAR, kind VARCHAR)")
    c.execute("INSERT INTO n VALUES ('a'), ('b')")
    c.execute("INSERT INTO e VALUES ('a', 'b', 'x')")
    c.execute(
        "CREATE PROPERTY GRAPH g VERTEX TABLES (n) EDGE TABLES (e SOURCE KEY (src) REFERENCES "
        "n (id) DESTINATION KEY (dst) REFERENCES n (id) LABEL e)"
    )
    head = "FROM GRAPH_TABLE (g MATCH p = ANY SHORTEST (a:n WHERE a.id = 'a')"
    tail = "{1,3}(b:n) COLUMNS (b.id))"
    queries = {
        "undirected shortest path": f"{head}-[x:e]-{tail}",
        "edge filter inside the path": f"{head}-[x:e WHERE x.kind = 'x']->{tail}",
    }
    return {
        name: attempt(lambda q=query: c.execute(q).fetchall()) for name, query in queries.items()
    }


def upgrade() -> dict:
    """A database written by an older release, opened by the pinned one."""
    write = (
        "import sys, ladybug as lb; c = lb.Connection(lb.Database(sys.argv[1])); "
        "c.execute('CREATE NODE TABLE A(id STRING PRIMARY KEY)'); "
        "c.execute(\"CREATE (:A {id: 'x'})\"); print(lb.storage_version)"
    )
    out = {"pinned": f"{lb.__version__} (storage {lb.storage_version})"}
    for version in OLDER:
        target = ROOT / f"written-by-{version}"
        made = subprocess.run(
            [
                "uv",
                "run",
                "--no-project",
                "--with",
                f"ladybug=={version}",
                "python",
                "-c",
                write,
                str(target),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if made.returncode:
            out[version] = f"could not write: {made.stderr[-200:]}"
            continue
        try:
            count = rows(database(target.name), "MATCH (a:A) RETURN count(*)")[0][0]
            out[version] = f"storage {made.stdout.strip()}: opened, {count} row"
        except Exception as error:
            out[version] = f"storage {made.stdout.strip()}: {error}"[:200]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upgrade", action="store_true")
    args = parser.parse_args()
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True)
    checks = [csv_dialect, read_only_surface, accents, export_schema_limit, duckpgq_limits]
    result = {}
    for check in [*checks, *([upgrade] if args.upgrade else [])]:
        try:
            result[check.__name__] = check()
        except Exception as error:
            result[check.__name__] = {"check_failed": f"{type(error).__name__}: {error}"[:300]}
        print(check.__name__, json.dumps(result[check.__name__], ensure_ascii=False), flush=True)
    out = HERE / "results" / f"findings-{sys.platform}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
