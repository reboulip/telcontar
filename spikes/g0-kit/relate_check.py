"""Gate G0, POC-1 follow-up: does a frozen Relate engine run on a clean Windows PC?

CI freezes this script with PyInstaller, as the product build would. Run ``relate_check.exe``:
it needs no Python and no network. It writes ``relate-check.json`` beside itself. It also lists
every DLL the process loaded from outside Windows and outside its own folder (expected: none).
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
HERE = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent


def loaded_modules() -> list[Path]:
    """Every module mapped in this process (Windows only)."""
    from ctypes import wintypes

    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    process = kernel32.GetCurrentProcess()
    modules = (wintypes.HMODULE * 1024)()
    needed = wintypes.DWORD()
    psapi.EnumProcessModules.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.HMODULE),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    psapi.EnumProcessModules(process, modules, ctypes.sizeof(modules), ctypes.byref(needed))
    psapi.GetModuleFileNameExW.argtypes = [
        wintypes.HANDLE,
        wintypes.HMODULE,
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    paths = []
    for handle in modules[: needed.value // ctypes.sizeof(wintypes.HMODULE)]:
        buffer = ctypes.create_unicode_buffer(1024)
        psapi.GetModuleFileNameExW(process, handle, buffer, len(buffer))
        paths.append(Path(buffer.value))
    return paths


def foreign_dlls() -> list[str]:
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve()
    out = []
    for path in loaded_modules():
        resolved = path.resolve()
        if resolved.is_relative_to(BUNDLE) or resolved.is_relative_to(windows):
            continue
        if resolved == Path(sys.executable).resolve():
            continue
        out.append(str(path))
    return out


def main() -> int:
    steps: dict[str, str] = {}
    state: dict = {}

    def step(name: str, action: Callable[[], None]) -> None:
        try:
            action()
            steps[name] = "PASS"
        except Exception as exc:  # the message is the evidence
            steps[name] = f"FAIL: {type(exc).__name__}: {exc}"[:900]

    def engine() -> None:
        import relate

        state["relate"] = relate
        db = relate.Database(":memory:")
        value = db.execute("RETURN 1 + 2 AS n").data
        if value != [{"n": 3}]:
            raise RuntimeError(f"unexpected result: {value}")
        db.close()

    def full_text() -> None:
        db = state["relate"].Database(":memory:")
        db.execute("CREATE (:P {id: 'a', label: 'Réunion sur la paie des salariés'})")
        db.execute(
            "CREATE FULLTEXT INDEX i FOR (n:P) ON EACH [n.label] "
            "OPTIONS {indexConfig: {`fulltext.analyzer`: 'standard-folding'}}"
        )
        found = db.execute(
            "CALL db.index.fulltext.queryNodes('i', 'reunion salaries') YIELD node "
            "RETURN node.id AS id"
        ).data
        if found != [{"id": "a"}]:
            raise RuntimeError(f"unexpected search result: {found}")
        db.close()

    def store_round_trip() -> None:
        folder = Path(tempfile.mkdtemp(prefix="relate-check-"))
        try:
            db = state["relate"].Database(str(folder / "graph"))
            db.execute("CREATE (:P {id: 'a'})-[:R {status: 'proposed'}]->(:P {id: 'b'})")
            db.close()
            again = state["relate"].Database(str(folder / "graph"))
            counts = (again.node_count(), again.relationship_count())
            again.close()
            if counts != (2, 1):
                raise RuntimeError(f"unexpected counts after reopen: {counts}")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    step("engine", engine)
    step("full text, accents folded", full_text)
    step("store on disk, reopened", store_round_trip)

    result: dict = {
        "ok": all(value == "PASS" for value in steps.values()),
        "windows": platform.platform(),
        "steps": steps,
    }
    if sys.platform == "win32":
        result["dlls_from_outside_windows_and_bundle"] = foreign_dlls()
    text = json.dumps(result, indent=1, ensure_ascii=False)
    (HERE / "relate-check.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    for name, value in steps.items():
        print(f"{name}: {'PASS' if value == 'PASS' else 'FAIL'}")
    if "--no-pause" not in sys.argv and sys.stdin and sys.stdin.isatty():
        input("Press Enter to close.")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
