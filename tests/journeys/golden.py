"""Golden files: the human output of a command, kept in ``tests/journeys/golden/`` and compared
after the parts that change from run to run are replaced by placeholders.

``TCT_UPDATE_GOLDEN=1 pytest tests/journeys -k phase30`` rewrites the files; review the diff before
committing it. The goldens hold Linux output (line ends, path separators): the journeys do not run
on the Windows CI.
"""

from __future__ import annotations

import difflib
import os
import re
from pathlib import Path

GOLDEN_DIR = Path(__file__).parent / "golden"
ULID = re.compile(r"\b[0-9A-HJKMNP-TV-Z]{26}\b")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")
MILLISECONDS = re.compile(r"\b\d+(?:\.\d+)? ms\b")


def normalise(text: str, *roots: Path) -> str:
    """Replace ids, timestamps, durations and the temporary base folder by placeholders."""
    for root in sorted({str(r) for r in roots} | {os.path.realpath(r) for r in roots}, key=len):
        text = text.replace(root, "<BASE>")
    text = TIMESTAMP.sub("<TIME>", text)
    text = ULID.sub("<ULID>", text)
    text = MILLISECONDS.sub("<N> ms", text)
    return "\n".join(line.rstrip() for line in text.splitlines()) + "\n"


def check_golden(name: str, text: str) -> None:
    """Compare ``text`` with ``golden/<name>.txt`` (or write it when ``TCT_UPDATE_GOLDEN=1``)."""
    path = GOLDEN_DIR / f"{name}.txt"
    if os.environ.get("TCT_UPDATE_GOLDEN") == "1":
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    assert path.is_file(), f"no golden file {path.name}: run with TCT_UPDATE_GOLDEN=1 and review it"
    expected = path.read_text(encoding="utf-8")
    if text != expected:
        diff = "".join(
            difflib.unified_diff(
                expected.splitlines(True), text.splitlines(True), "golden", "actual"
            )
        )
        raise AssertionError(f"{path.name} differs (TCT_UPDATE_GOLDEN=1 rewrites it):\n{diff}")
