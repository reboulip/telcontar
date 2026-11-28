"""Use a synthetic corpus in a test without ever touching the generated original."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from benchmarks.corpusgen.cache import load_ground_truth, mtime_seconds


def copy_corpus(source: Path, destination: Path) -> dict:
    """Copy ``source/tree`` to ``destination`` and return the ground truth.

    Git keeps neither empty folders nor modification times, so both are restored from the
    ground truth. ``destination`` must not exist.
    """
    truth = load_ground_truth(source)
    shutil.copytree(Path(source) / "tree", destination)
    for folder in truth["empty_dirs"]:
        (destination / folder).mkdir(parents=True, exist_ok=True)
    for document in truth["documents"]:
        seconds = mtime_seconds(document["fs_mtime"])
        os.utime(destination / document["path"], (seconds, seconds))
    return truth
