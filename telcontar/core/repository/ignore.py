""".tctignore: which paths a scan never looks at (gitignore syntax, through ``pathspec``).

Three things are excluded in code, **before** any pattern runs, so a user line such as ``!.tct/``
can never bring them back:

- any component named ``.tct`` (the repository, the trash and nested bases);
- the root ``.tctignore`` file itself;
- the telcontar data directory, if it happens to sit inside the base.

``GitIgnoreSpec`` follows git's own rules, including re-inclusion edge cases. A folder-only
pattern (``/folder/``) only matches a candidate written with a trailing slash, so ``is_ignored``
adds one for directories. The matcher is loaded afresh for every scan and never cached.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable
from pathlib import Path

from pathspec import GitIgnoreSpec

from telcontar.core.repository.layout import IGNORE_FILE, LEGACY_DIR, TCT_DIR


class IgnoreMatcher:
    """Decides whether a base-relative POSIX path is ignored."""

    def __init__(self, lines: Iterable[str] = (), *, data_dir_rel: str | None = None) -> None:
        self._fold = sys.platform == "win32"
        patterns = [line.casefold() if self._fold else line for line in lines]
        self._spec = GitIgnoreSpec.from_lines(patterns)
        self._data_dir = self._key(data_dir_rel) if data_dir_rel else None

    @classmethod
    def load(cls, root: Path, *, data_dir: Path | None = None) -> IgnoreMatcher:
        """Read ``<root>/.tctignore`` (UTF-8, a BOM is accepted); a missing file means no patterns."""
        try:
            text = (root / IGNORE_FILE).read_bytes().decode("utf-8-sig")
        except FileNotFoundError:
            text = ""
        return cls(text.splitlines(), data_dir_rel=_relative_inside(data_dir, root))

    def _key(self, rel: str) -> str:
        return rel.casefold() if self._fold else rel

    def is_ignored(self, rel: str, is_dir: bool = False) -> bool:
        """True if ``rel`` (POSIX, relative to the base, no leading ``./``) is excluded."""
        key = self._key(rel)
        parts = key.split("/")
        if any(part.casefold() == TCT_DIR for part in parts):
            return True
        if any(part == LEGACY_DIR or part.startswith(LEGACY_DIR + ".migrated-") for part in parts):
            return True  # the 1.x state folder, and its renamed copy once migrated
        if key == self._key(IGNORE_FILE):
            return True
        if self._data_dir is not None and (
            key == self._data_dir or key.startswith(self._data_dir + "/")
        ):
            return True
        # git: a file cannot be re-included when a parent folder is excluded. The walk prunes such
        # folders; checking each parent here gives a recorded path the same answer.
        for depth in range(1, len(parts)):
            if self._spec.match_file("/".join(parts[:depth]) + "/"):
                return True
        return self._spec.match_file(key + "/" if is_dir else key)


def _relative_inside(path: Path | None, root: Path) -> str | None:
    """``path`` relative to ``root`` as POSIX, or ``None`` if it is not inside ``root``."""
    if path is None:
        return None
    candidates = [(Path(os.path.abspath(path)), Path(os.path.abspath(root)))]
    candidates.append((Path(os.path.realpath(path)), Path(os.path.realpath(root))))
    for inner, outer in candidates:
        try:
            relative = inner.relative_to(outer)
        except ValueError:
            continue
        return relative.as_posix() if relative.parts else None
    return None
