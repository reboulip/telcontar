"""Create, in a working copy only, the files whose names no portable tree may hold.

The names come from ``plan_check_cases`` in the ground truth (paths over 260 and 400 characters,
forbidden characters, reserved names, trailing dots and spaces, a case collision). They are never
committed: Windows could not check them out. POSIX only.
"""

from __future__ import annotations

import os
from pathlib import Path


def apply_hostile_overlay(tree: Path, truth: dict) -> list[str]:
    """Write one small file per plan-check case under ``tree``; return the paths created.

    Nothing is ever overwritten: a target that exists (the case collision on a case-insensitive
    file system) is skipped.
    """
    if os.name != "posix":
        raise RuntimeError("the hostile overlay needs a POSIX file system")
    created = []
    for case in truth["plan_check_cases"]:
        target = Path(tree) / case["target"]
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("xb") as handle:
                handle.write(f"hostile fixture: {case['target']}\n".encode())
        except FileExistsError:
            continue
        created.append(case["target"])
    return created
