"""The naming convention: a pattern such as ``{date:%Y-%m-%d} {type} - {title}``."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date

from pathvalidate import sanitize_filename

_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
_FIELD = re.compile(r"[a-z][a-z0-9_]*")
_DATE_FORMAT = re.compile(r"(%[Ymd]|[-_. ])+")


def placeholders(pattern: str) -> list[str]:
    """The fields a pattern needs. Raise ``ValueError`` for a pattern that cannot be rendered."""
    names = []
    for inner in _PLACEHOLDER.findall(pattern):
        name, colon, fmt = inner.partition(":")
        if not _FIELD.fullmatch(name):
            raise ValueError(f"{{{inner}}} does not name a field")
        if colon and (name != "date" or not _DATE_FORMAT.fullmatch(fmt)):
            raise ValueError(f"{{{inner}}}: only {{date:...}} takes a format, of %Y, %m and %d")
        names.append(name)
    rest = _PLACEHOLDER.sub("", pattern)
    if "{" in rest or "}" in rest:
        raise ValueError("a brace is not closed")
    if "/" in rest or "\\" in rest:
        raise ValueError("a naming pattern names a file, not a folder")
    if not names:
        raise ValueError("a naming pattern needs at least one {field}")
    return names


def render(pattern: str, values: Mapping[str, str], ext: str, max_length: int | None) -> str | None:
    """The file name the pattern gives, with ``ext`` (``".pdf"``); ``None`` when a field is
    missing or a date is not a date."""
    missing = False

    def fill(match: re.Match[str]) -> str:
        nonlocal missing
        name, _, fmt = match.group(1).partition(":")
        value = str(values.get(name) or "").strip()
        if value and fmt:
            try:
                value = date.fromisoformat(value[:10]).strftime(fmt)
            except ValueError:
                value = ""
        if not value:
            missing = True
        return str(sanitize_filename(value, platform="universal", replacement_text="-"))

    stem = _PLACEHOLDER.sub(fill, pattern).strip(" .")
    if missing or not stem:
        return None
    if max_length is not None:
        stem = stem[: max(1, max_length - len(ext))].rstrip(" .")
    return stem + ext
