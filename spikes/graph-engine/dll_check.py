"""Windows only: does ``ladybug`` load, and what does it need beside its wheel?

The Windows x64 binary imports ``libssl-3-x64.dll`` and ``libcrypto-3-x64.dll`` at load time and
the wheel does not hold them. (The ARM64 wheel holds its own OpenSSL DLLs in ``ladybug.libs``.) A CI runner has OpenSSL installed, so a pass here does not show that a
clean desktop passes: record where the DLLs are. If the engine does not load, copy them beside
the extension module (what an application bundle would do) and try again.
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
DLLS = ("libssl-3-x64.dll", "libcrypto-3-x64.dll")
PROBE = (
    "import ladybug as lb; c = lb.Connection(lb.Database(':memory:', buffer_pool_size=2**26)); "
    "print(c.execute('RETURN 1').get_next())"
)


def loads() -> dict:
    run = subprocess.run(
        [sys.executable, "-c", PROBE], capture_output=True, text=True, check=False, timeout=120
    )
    lines = (run.stdout if run.returncode == 0 else run.stderr).strip().splitlines()
    return {"ok": run.returncode == 0, "output": " | ".join(lines[-3:])[:600]}


def candidates() -> list[str]:
    folders = [
        Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32",
        Path(r"C:\Program Files\OpenSSL\bin"),
        Path(r"C:\Program Files\OpenSSL-Win64\bin"),
        Path(r"C:\Program Files\Git\mingw64\bin"),
        *(Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p),
    ]
    found = [str(f) for f in folders if all((f / name).is_file() for name in DLLS)]
    return list(dict.fromkeys(found))


def main() -> int:
    if sys.platform != "win32":
        print("not Windows: nothing to check")
        return 0
    result: dict = {
        "machine": platform.machine(),
        "dll_folders_on_machine": candidates(),
        "as_installed": loads(),
    }
    result["in_system32"] = any(f.lower().endswith("system32") for f in candidates())
    if not result["as_installed"]["ok"] and result["dll_folders_on_machine"]:
        package = Path(find_spec("ladybug").origin).parent
        source = Path(result["dll_folders_on_machine"][0])
        for name in DLLS:
            shutil.copy2(source / name, package / name)
        result["bundled_from"] = str(source)
        result["after_bundling"] = loads()
    out = HERE / "results" / "windows-openssl.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))
    final = result.get("after_bundling", result["as_installed"])
    return 0 if final["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
