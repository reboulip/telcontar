"""Gate G0, POC-1: does a frozen LadybugDB, with its ``fts`` extension, run on a clean Windows PC?

CI freezes this script with PyInstaller, as the product build would, and adds the two OpenSSL DLLs.
Run ``lbug_check.exe``: it needs no Python and no network. It writes ``clean-check.json``.
"""

from __future__ import annotations

import ctypes
import json
import platform
import sys
from collections.abc import Callable
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
HERE = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
RUNTIME_DLLS = ("libssl-3-x64.dll", "libcrypto-3-x64.dll", "MSVCP140.dll")


def loaded_from(name: str) -> str | None:
    """Folder the process took this DLL from: the bundle, or the machine."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    handle = kernel32.GetModuleHandleW(name)
    if not handle:
        return None
    buffer = ctypes.create_unicode_buffer(1024)
    kernel32.GetModuleFileNameW(handle, buffer, len(buffer))
    path = Path(buffer.value)
    return "bundle" if path.is_relative_to(BUNDLE) else str(path.parent)


def main() -> int:
    steps: dict[str, str] = {}
    engine: dict = {}

    def step(name: str, action: Callable[[], None]) -> None:
        try:
            action()
            steps[name] = "PASS"
        except Exception as exc:  # the message is the evidence
            steps[name] = f"FAIL: {type(exc).__name__}: {exc}"[:900]

    def open_engine() -> None:
        import ladybug

        database = ladybug.Database(":memory:", buffer_pool_size=2**28)
        engine["db"], engine["connection"] = database, ladybug.Connection(database)
        rows("RETURN 1")

    def rows(query: str) -> list:
        result = engine["connection"].execute(query)
        return [result.get_next() for _ in iter(result.has_next, False)]

    def full_text() -> None:
        extension = (BUNDLE / "libfts.lbug_extension").as_posix()
        rows(f"LOAD EXTENSION '{extension}'")
        rows("CREATE NODE TABLE P(id STRING PRIMARY KEY, label STRING)")
        rows("CREATE (:P {id: 'a', label: 'la paie des salaries'})")
        rows("CALL CREATE_FTS_INDEX('P', 'i', ['label'], stemmer := 'french')")
        found = rows("CALL QUERY_FTS_INDEX('P', 'i', 'paie') RETURN node.id")
        if found != [["a"]]:
            raise RuntimeError(f"unexpected search result: {found}")

    step("engine", open_engine)
    step("fts extension", full_text)

    result = {
        "ok": all(value == "PASS" for value in steps.values()),
        "windows": platform.platform(),
        "steps": steps,
        "dlls_loaded_from": {name: loaded_from(name) for name in RUNTIME_DLLS},
    }
    text = json.dumps(result, indent=1)
    (HERE / "clean-check.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    for name, value in steps.items():
        print(f"{name}: {'PASS' if value == 'PASS' else 'FAIL'}")
    if "--no-pause" not in sys.argv and sys.stdin and sys.stdin.isatty():
        input("Press Enter to close.")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
