"""What ``daemon.log`` may say (BL50): the user can pass it to the developers, so it holds no
document name, folder or content.

A record names the command, the type of the error and the lines of code. The words of an exception
stay only when they cannot come from a document. Each record carries the version: one written
before this rule has none, and ``logs.report`` never offers it.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import traceback
from types import TracebackType

from telcontar import __version__
from telcontar.core.errors import ErrorCode, TctError

FORMAT = f"%(asctime)s %(process)d v{__version__} %(levelname)s %(name)s %(message)s"
ANY_RECORD = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} ")
RECORD = re.compile(
    r"^(?P<at>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d{3} \d+ (?P<rest>v\S+ (?P<level>[A-Z]+) (?P<name>\S+) .*)$",
    re.S,
)
QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
CODE_ERRORS = (ImportError, AttributeError, TypeError, NameError)
"""Their words are names of the code."""
CHAIN = 10


def words(exc: BaseException) -> str:
    """The part of an exception's message that says nothing of a document."""
    if isinstance(exc, OSError):
        if exc.errno is None:  # raised by the code, with words that may name a file
            return ""
        windows = getattr(exc, "winerror", None)
        return f": {exc.strerror} (errno {exc.errno}{f', winerror {windows}' if windows else ''})"
    if isinstance(exc, TctError):
        return f": {_unquoted(exc.message)}" if exc.code == ErrorCode.internal else f": {exc.code}"
    if isinstance(exc, sqlite3.Error):  # a search error quotes what was searched
        return f": {_unquoted(str(exc))}"
    return f": {exc}" if isinstance(exc, CODE_ERRORS) else ""


def _unquoted(text: str) -> str:
    return QUOTED.sub("'...'", text)


class LogFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__(FORMAT)

    def formatException(
        self,
        ei: tuple[type[BaseException], BaseException, TracebackType | None]
        | tuple[None, None, None],
    ) -> str:
        parts: list[str] = []
        exc = ei[1]
        while exc is not None and len(parts) < CHAIN:
            frames = "".join(traceback.format_tb(exc.__traceback__))
            parts.append(f"{frames}{type(exc).__name__}{words(exc)}")
            exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
        return "\ncaused by:\n".join(parts)
