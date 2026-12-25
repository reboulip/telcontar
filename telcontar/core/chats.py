"""The conversations of the app's dialogue, one JSON file each under
``TCT_HOME/kbs/<id>/chats/`` (user request, Gate G5: go back to a past conversation).

A file holds what the user said and saw, and the messages the model needs to go on. Those carry
tool results, so document text: they stay in the user's private local state, beside the text cache,
and never go in ``.tct/``, which travels with the folder.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from telcontar.core.clock import now_iso, utc_now
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import ensure_private_dir
from telcontar.core.ids import is_ulid
from telcontar.core.repository.jsonl import write_atomic

LISTED = 30
TITLE = 80


def _file(folder: Path, chat_id: str) -> Path:
    if not is_ulid(chat_id):  # it comes from a caller and names a file
        raise TctError(ErrorCode.invalid_argument, "not a conversation id")
    return folder / "chats" / f"{chat_id}.json"


def turns(folder: Path, chat_id: str) -> list[dict[str, Any]]:
    """The turns of a conversation, oldest first; none when it is new (or its file is damaged)."""
    try:
        found = json.loads(_file(folder, chat_id).read_text(encoding="utf-8"))["turns"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return list(found)


def title_of(said: str) -> str:
    """A conversation is named after the first line the user wrote."""
    return said.strip().split("\n")[0][:TITLE]


def add_turn(folder: Path, chat_id: str, turn: dict[str, Any]) -> None:
    # shortcut: a turn rewrites the whole file, and no conversation is ever removed; split the file
    # and add a removal if they grow large.
    path = _file(folder, chat_id)
    before = turns(folder, chat_id)
    ensure_private_dir(path.parent)
    title = title_of(str((before or [turn])[0]["user"]))
    whole = {"title": title, "updated_at": now_iso(utc_now), "turns": [*before, turn]}
    write_atomic(path, json.dumps(whole, ensure_ascii=False).encode("utf-8"))


def listing(folder: Path) -> list[dict[str, Any]]:
    """The last conversations, newest first."""
    rows = []
    for path in (folder / "chats").glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            row = {"chat_id": path.stem, "title": data["title"], "updated_at": data["updated_at"]}
        except (OSError, ValueError, KeyError, TypeError):
            continue
        rows.append(row)
    return sorted(rows, key=lambda row: str(row["updated_at"]), reverse=True)[:LISTED]
