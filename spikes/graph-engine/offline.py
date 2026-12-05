"""What works with vendored extension files and an empty home folder, and what does not.

Every check runs in a child process whose HOME points to an empty folder, so an engine cannot
reuse an extension installed earlier. Results go to ``results/offline-<platform>.json``.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from fetch_extensions import fetch, path_of
from projection import CACHE

HERE = Path(__file__).resolve().parent
ROOT = CACHE / "offline"

LADYBUG_PRELUDE = """
import ladybug as lb
db = lb.Database(DB, buffer_pool_size=256 * 1024 * 1024)
c = lb.Connection(db)
def go(q):
    r = c.execute(q)
    return [r.get_next() for _ in iter(r.has_next, False)]
"""
FTS = 'c.execute("LOAD EXTENSION \'" + EXT + "/ladybug/libfts.lbug_extension\'")\n'
DUCK_PRELUDE = """
import duckdb
c = duckdb.connect(DB, config={"autoinstall_known_extensions": False,
                               "autoload_known_extensions": False})
def go(q):
    return c.execute(q).fetchall()
"""

CHECKS = {
    "ladybug: vendored FTS loads, indexes and searches": LADYBUG_PRELUDE
    + FTS
    + """
go("CREATE NODE TABLE P(id STRING PRIMARY KEY, label STRING)")
go("CREATE (:P {id: 'a', label: 'la paie des salaries'})")
go("CALL CREATE_FTS_INDEX('P', 'i', ['label'], stemmer := 'french')")
print(go("CALL QUERY_FTS_INDEX('P', 'i', 'paie') RETURN node.id"))
""",
    "ladybug: indexed database without the extension, read": LADYBUG_PRELUDE
    + "print(go('MATCH (p:P) RETURN count(*)'))\n",
    "ladybug: indexed database without the extension, write": LADYBUG_PRELUDE
    + "go(\"CREATE (:P {id: 'b', label: 'x'})\"); print(go('MATCH (p:P) RETURN count(*)'))\n",
    "ladybug: vendored algo extension": LADYBUG_PRELUDE
    + """
c.execute("LOAD EXTENSION '" + EXT + "/ladybug/libalgo.lbug_extension'")
go("CREATE NODE TABLE Q(id STRING PRIMARY KEY)")
go("CREATE REL TABLE K(FROM Q TO Q)")
go("CREATE (:Q {id: 'a'})-[:K]->(:Q {id: 'b'})")
go("CALL PROJECT_GRAPH('g', ['Q'], ['K'])")
print("page_rank", go("CALL page_rank('g') RETURN node.id, rank"))
print("louvain", go("CALL louvain('g') RETURN node.id, louvain_id"))
""",
    "ladybug: INSTALL downloads at run time": LADYBUG_PRELUDE + "print(go('INSTALL fts'))\n",
    "duckdb: shipped extension directory, LOAD by name": DUCK_PRELUDE
    + """
c.execute("SET extension_directory = '" + EXT + "/duckdb'")
c.execute("LOAD duckpgq")
c.execute("LOAD fts")
c.execute("SET active_grammar_extensions = ['duckpgq']")
go("CREATE TABLE n(id VARCHAR PRIMARY KEY, label VARCHAR)")
go("CREATE TABLE e(src VARCHAR, dst VARCHAR)")
go("INSERT INTO n VALUES ('a', 'la paie'), ('b', 'x')")
go("INSERT INTO e VALUES ('a', 'b')")
go("CREATE PROPERTY GRAPH g VERTEX TABLES (n) EDGE TABLES (e SOURCE KEY (src) "
   "REFERENCES n (id) DESTINATION KEY (dst) REFERENCES n (id) LABEL e)")
go("PRAGMA create_fts_index('n', 'id', 'label', stemmer='french', stopwords='none')")
print(go("FROM GRAPH_TABLE (g MATCH (a:n)-[k:e]->(b:n) COLUMNS (a.id, b.id))"))
""",
    "duckdb: duckpgq file loaded by path": DUCK_PRELUDE
    + """
import pathlib
found = next(pathlib.Path(EXT + "/duckdb").rglob("duckpgq.duckdb_extension"))
c.execute("LOAD '" + found.as_posix() + "'")
print("loaded")
""",
    "duckdb: empty extension directory, no download allowed": DUCK_PRELUDE
    + "c.execute('LOAD duckpgq'); print('loaded')\n",
    "sqlite: fts5 built in": """
import sqlite3
c = sqlite3.connect(DB)
c.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='unicode61 remove_diacritics 2')")
c.execute("INSERT INTO t VALUES ('la paie des salariés')")
print(sqlite3.sqlite_version, c.execute("SELECT * FROM t WHERE t MATCH 'salaries'").fetchall())
""",
}


def run(name: str, code: str, home: Path) -> dict:
    engine = name.split(":")[0]
    database = (ROOT / f"{engine}.db").as_posix()
    header = f"DB = {database!r}\nEXT = {path_of('').as_posix().rstrip('/')!r}\n"
    environment = os.environ | {"HOME": str(home), "USERPROFILE": str(home)}
    child = subprocess.run(
        [sys.executable, "-c", header + code],
        capture_output=True,
        text=True,
        env=environment,
        timeout=600,
        check=False,
    )
    lines = (child.stdout if child.returncode == 0 else child.stderr).strip().splitlines()
    return {
        "ok": child.returncode == 0,
        "returncode": child.returncode,
        "output": " | ".join(lines[-3:] if child.returncode else lines)
        .replace(str(HERE), "<spike>")
        .replace(str(Path.home()), "<home>")[:500],
    }


def main() -> None:
    result: dict = {
        "platform": sys.platform,
        "machine": platform.machine(),
        "extensions": fetch(),
        "checks": {},
    }
    shutil.rmtree(ROOT, ignore_errors=True)
    for number, (name, code) in enumerate(CHECKS.items()):
        home = ROOT / f"home{number}"
        home.mkdir(parents=True)
        entry = run(name, code, home)
        written = [p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()]
        entry["files_written_to_home"] = written
        result["checks"][name] = entry
        print(f"{'ok  ' if entry['ok'] else 'FAIL'} {name}: {entry['output'][:200]}", flush=True)
    results = HERE / "results"
    results.mkdir(exist_ok=True)
    out = results / f"offline-{sys.platform}.json"
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
