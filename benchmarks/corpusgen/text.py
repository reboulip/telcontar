"""Locale-free text helpers (no ``locale``, no time zone database)."""

from __future__ import annotations

import re
import unicodedata
from datetime import date

MONTHS = {
    "fr": [
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    ],
    "en": [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ],
}

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def long_date(iso: str, language: str) -> str:
    day = date.fromisoformat(iso)
    number = "1er" if language == "fr" and day.day == 1 else str(day.day)
    return f"{number} {MONTHS[language][day.month - 1]} {day.year}"


def short_date(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{day.day:02d}/{day.month:02d}/{day.year}"


def ascii_slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", plain).strip("_").lower()


def safe_name(stem: str, limit: int = 70) -> str:
    """A Windows-safe, NFC file name stem."""
    cleaned = _FORBIDDEN.sub("-", unicodedata.normalize("NFC", stem))
    name = " ".join(cleaned.split())
    if len(name) > limit:
        name = name[: limit + 1].rsplit(" ", 1)[0][:limit]  # cut between words
    return name.rstrip(" .-_")
