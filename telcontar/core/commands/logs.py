"""``logs.report``: the errors of the log, as a text the user reads and may pass to the developers
(BL50). For the user only. It sends nothing."""

from __future__ import annotations

import platform
import re
from pathlib import Path

from pydantic import BaseModel

from telcontar import __version__
from telcontar.core.commands import NoParams, command
from telcontar.core.context import CallContext
from telcontar.core.home import user_home
from telcontar.core.logs import ANY_RECORD, RECORD
from telcontar.install import update

FORM = f"https://github.com/{update.REPO}/issues/new?template=report.yml"
MOST = 50_000
"""Characters: the body of a GitHub issue holds 65,536."""
LONGEST = 10_000
"""Characters of one error: a deep recursion must not push out all the others."""
IDS = re.compile(r"\b[0-9A-HJKMNP-TV-Z]{26}\b|sha256:[0-9a-f]+")
"""A job or a document: the same error on another one is still the same error."""
LEVELS = {"WARNING", "ERROR", "CRITICAL"}


class LogReport(BaseModel):
    text: str
    problems: int
    """Different errors in ``text``."""
    log_file: str
    url: str
    """The public form. The text is never in this address: opening it would send it."""


def _records(log_file: Path) -> list[str]:
    """The records of the log and of its older parts, the oldest first."""
    found: list[str] = []
    for path in [log_file.with_name(f"{log_file.name}.{n}") for n in (3, 2, 1)] + [log_file]:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            if ANY_RECORD.match(line) or not found:
                found.append(line)
            else:
                found[-1] += "\n" + line
    return found


@command("logs.report", params=NoParams, result=LogReport, read_only=True, needs_kb=False)
def logs_report(ctx: CallContext, params: NoParams) -> LogReport:
    """The warnings and errors of the log, each one once, at the last time it came."""
    ctx.require_user("reading the log")
    log_file = ctx.engine.home.log_file
    last: dict[str, str] = {}  # the error without its ids -> its last record
    for record in _records(log_file):
        match = RECORD.match(record)
        if match and match["level"] in LEVELS and match["name"].startswith("telcontar"):
            rest = match["rest"]
            if len(rest) > LONGEST:
                rest = f"{rest[:2000]}\n[...]\n{rest[2000 - LONGEST :]}"
            same = IDS.sub("", rest)
            last.pop(same, None)
            last[same] = f"{match['at']} {rest}"
    kept: list[str] = []
    room = MOST
    for record in reversed(last.values()):  # the newest first in the room there is
        room -= len(record) + 2
        if room < 0:
            break
        kept.insert(0, record)
    head = (
        f"telcontar {__version__} ({update.how_installed()}), {platform.platform()}, "
        f"Python {platform.python_version()}"
    )
    text = "\n\n".join([head, *kept]).replace(str(user_home()), "~")
    return LogReport(text=text, problems=len(kept), log_file=str(log_file), url=FORM)
