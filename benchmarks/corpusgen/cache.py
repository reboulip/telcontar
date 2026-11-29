"""Generate a corpus on disk, atomically, and reuse it.

Layout: ``<root>/<corpus>-<size>/{ground_truth.json.gz,tree/,.corpusgen-complete}``. The committed
S corpora live under ``tests/fixtures/corpora/``; everything else goes to the gitignored
``benchmarks/.cache/corpora/<corpus>-<size>-s<seed>/``.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from functools import partial
from importlib.metadata import version
from pathlib import Path

from benchmarks.corpusgen import GENERATOR_VERSION, groundtruth
from benchmarks.corpusgen.corpora import CORPORA
from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.pipeline import Rendered, build_plan, describe_only, render

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parents[1]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "corpora"
CACHE_DIR = REPO_ROOT / "benchmarks" / ".cache" / "corpora"
MARKER = ".corpusgen-complete"
TRUTH_NAME = "ground_truth.json.gz"


def mtime_seconds(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()


def fingerprint() -> str:
    """Changes whenever the generator's sources, data or writer libraries change."""
    digest = hashlib.sha256()
    sources = (p for p in PACKAGE_DIR.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    for source in sorted(sources, key=lambda p: p.relative_to(PACKAGE_DIR).as_posix()):
        digest.update(source.relative_to(PACKAGE_DIR).as_posix().encode())
        digest.update(source.read_bytes())
    for library in ("python-docx", "python-pptx", "openpyxl", "reportlab"):
        digest.update(f"{library}={version(library)}".encode())
    return digest.hexdigest()


def corpus_dir(
    name: str, size: str, seed: int = 42, root: Path | None = None, manifest_only: bool = False
) -> Path:
    suffix = "-manifest" if manifest_only else ""
    if root is not None:
        return Path(root) / f"{name}-{size}{suffix}"
    return CACHE_DIR / f"{name}-{size}-s{seed}{suffix}"


def _marker(directory: Path) -> dict | None:
    try:
        return json.loads((directory / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _emit(spec: DocSpec, tree: Path) -> Rendered:
    data, rendered = render(spec)
    target = tree / spec.path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    seconds = mtime_seconds(spec.fs_mtime)
    os.utime(target, (seconds, seconds))
    return rendered


def _render_all(docs: list[DocSpec], tree: Path, jobs: int) -> Iterator[Rendered]:
    work = partial(_emit, tree=tree)
    if jobs <= 1:
        yield from map(work, docs)
        return
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        yield from pool.map(work, docs, chunksize=16)


def generate(
    name: str,
    size: str,
    seed: int,
    target: Path,
    *,
    jobs: int = 1,
    manifest_only: bool = False,
) -> Path:
    """(Re)build one corpus into ``target``, which appears only once it is complete."""
    corpus = CORPORA[name]
    target = Path(target)
    if target.exists() and any(target.iterdir()) and _marker(target) is None:
        raise FileExistsError(f"{target} is not a generated corpus; refusing to replace it")
    plan = build_plan(corpus, size, seed)
    target.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".tmp-", dir=target.parent))
    try:
        if manifest_only:
            results: Iterator[Rendered] = map(describe_only, plan.docs)
        else:
            (work / "tree").mkdir()
            for empty in plan.empty_dirs:
                (work / "tree" / empty).mkdir(parents=True, exist_ok=True)
            for extra in plan.clutter:
                path = work / "tree" / extra.path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(extra.data)
                seconds = mtime_seconds(extra.fs_mtime)
                os.utime(path, (seconds, seconds))
            results = _render_all(plan.docs, work / "tree", jobs)
        rendered = {doc.key: result for doc, result in zip(plan.docs, results, strict=True)}
        truth = groundtruth.build(plan, rendered, corpus.profile, manifest_only)
        groundtruth.validate(truth)
        (work / TRUTH_NAME).write_bytes(groundtruth.dump(truth))
        marker = {"generator_version": GENERATOR_VERSION, "seed": seed, "size": size}
        if target.parent.resolve() != FIXTURES_DIR:  # committed bytes must not follow sources
            marker["fingerprint"] = fingerprint()
        (work / MARKER).write_bytes((json.dumps(marker, indent=2) + "\n").encode())
        work.chmod(0o755)  # mkdtemp creates 0o700
        if target.exists():
            shutil.rmtree(target)
        os.replace(work, target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return target


def ensure_corpus(
    name: str,
    size: str = "S",
    seed: int = 42,
    *,
    root: Path | None = None,
    force: bool = False,
    jobs: int = 1,
    manifest_only: bool = False,
) -> Path:
    """Return the directory of the corpus, generating it only when needed.

    Without ``root``, a committed fixture of the same seed is returned as it is. A cached corpus
    is rebuilt when the generator changed. Treat the result as read-only: copy it before any
    mutation (``tests/support/corpora.py::copy_corpus``).
    """
    if root is None and not force and not manifest_only:
        committed = FIXTURES_DIR / f"{name}-{size}"
        marker = _marker(committed)
        if marker and marker["seed"] == seed and marker["generator_version"] == GENERATOR_VERSION:
            return committed
    target = corpus_dir(name, size, seed, root, manifest_only)
    marker = _marker(target)
    if not force and marker and marker.get("fingerprint") == fingerprint():
        if marker["seed"] == seed:
            return target
    return generate(name, size, seed, target, jobs=jobs, manifest_only=manifest_only)


def load_ground_truth(path: Path) -> dict:
    """Read a ground truth from a corpus directory or from the ``.json.gz`` file itself."""
    path = Path(path)
    if path.is_dir():
        path = path / TRUTH_NAME
    return groundtruth.load(path.read_bytes())


def copy_tree(source: Path, destination: Path) -> dict:
    """Copy ``source/tree`` to ``destination`` and return the ground truth.

    Git keeps neither empty folders nor modification times, so both are restored from the
    ground truth. ``destination`` must not exist.
    """
    truth = load_ground_truth(source)
    shutil.copytree(Path(source) / "tree", destination)
    for folder in truth["empty_dirs"]:
        (destination / folder).mkdir(parents=True, exist_ok=True)
    for entry in (*truth["documents"], *truth["clutter"]):
        seconds = mtime_seconds(entry["fs_mtime"])
        os.utime(destination / entry["path"], (seconds, seconds))
    return truth
