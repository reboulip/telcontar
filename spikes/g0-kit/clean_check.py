"""Gate G0, POC-1: on a clean Windows PC, do LadybugDB and its ``fts`` extension load with the
two bundled OpenSSL DLLs? Run through ``run_clean_check.ps1``. Writes ``clean-check.json``.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPENSSL = ("libssl-3-x64.dll", "libcrypto-3-x64.dll")

OPEN = """
import ladybug as lb
db = lb.Database(':memory:', buffer_pool_size=2**28)
c = lb.Connection(db)
def go(q):
    r = c.execute(q)
    return [r.get_next() for _ in iter(r.has_next, False)]
print(go('RETURN 1'))
"""

FTS = (
    OPEN
    + """
c.execute("LOAD EXTENSION '" + EXTENSION + "'")
go("CREATE NODE TABLE P(id STRING PRIMARY KEY, label STRING)")
go("CREATE (:P {id: 'a', label: 'la paie des salaries'})")
go("CALL CREATE_FTS_INDEX('P', 'i', ['label'], stemmer := 'french')")
assert go("CALL QUERY_FTS_INDEX('P', 'i', 'paie') RETURN node.id") == [['a']]
print('fts ok')
"""
)


def run(code: str) -> dict:
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False, timeout=300
    )
    text = done.stdout if done.returncode == 0 else done.stderr
    return {"ok": done.returncode == 0, "output": " | ".join(text.strip().splitlines()[-3:])[:500]}


def where(name: str) -> list[str]:
    folders = [Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"]
    folders += [Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    return list(dict.fromkeys(str(f) for f in folders if (f / name).is_file()))


def main() -> int:
    package = Path(find_spec("ladybug").origin).parent
    for name in OPENSSL:  # a second run must start from the wheel as published
        (package / name).unlink(missing_ok=True)
    facts = {
        "windows": platform.platform(),
        "python": platform.python_version(),
        "openssl_already_on_machine": {n: where(n) for n in OPENSSL},
        "msvcp140_on_machine": where("MSVCP140.dll"),
    }
    steps = {"1_as_installed": run(OPEN)}
    for name in OPENSSL:
        shutil.copy2(HERE / name, package / name)
    steps["2_with_bundled_openssl"] = run(OPEN)
    extension = (HERE / "libfts.lbug_extension").as_posix()
    steps["3_fts_extension"] = run(f"EXTENSION = {extension!r}\n" + FTS)

    ok = steps["2_with_bundled_openssl"]["ok"] and steps["3_fts_extension"]["ok"]
    result = {"ok": ok, "facts": facts, "steps": steps}
    (HERE / "clean-check.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))
    print()
    print("As installed (a failure is expected on a clean PC):", steps["1_as_installed"]["ok"])
    print("With the two OpenSSL DLLs:", "PASS" if steps["2_with_bundled_openssl"]["ok"] else "FAIL")
    print("fts extension:", "PASS" if steps["3_fts_extension"]["ok"] else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
