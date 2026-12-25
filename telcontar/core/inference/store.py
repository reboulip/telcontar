"""The local store of tier-0 weights: where they live, whether they are whole, how to get them.

Weights go under ``<TCT_HOME>/models/<repo>/<revision[:12]>/``. A file counts as installed when it
has its pinned size (cheap, used by routing); ``verify`` re-hashes it (``tct models verify``).
``pull`` downloads from Hugging Face or from ``[models] mirror`` (a ``file://`` folder works) and
keeps a file only if its SHA-256 is the pinned one. Stdlib only.
"""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.inference.manifest import ModelEntry, ModelFile

DEFAULT_SOURCE = "https://huggingface.co"
DISK_MARGIN = 500 * 2**20
"""Free space to keep after a download."""
EXTRAS = ("onnxruntime", "tokenizers", "numpy")


def model_dir(home: TctHome, entry: ModelEntry) -> Path:
    return home.models_dir / entry.repo.replace("/", "--") / entry.revision[:12]


def file_path(home: TctHome, entry: ModelEntry, file: ModelFile | str) -> Path:
    rel = file if isinstance(file, str) else file.path
    return model_dir(home, entry) / rel


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def unavailable(reason: str, entry: ModelEntry, message: str, hint: str) -> TctError:
    return TctError(
        ErrorCode.model_unavailable,
        message,
        hint,
        {"reason": reason, "model": entry.key},
    )


def _empty(part: Path) -> None:
    """Free the space of a download that failed. Nothing is ever deleted (the never-delete rule):
    the empty ``.part`` file is overwritten by the next pull, and is never used as a model file."""
    if part.exists():
        part.write_bytes(b"")


def extras_missing() -> list[str]:
    """The packages of the ``local`` extra that are not installed."""
    return [name for name in EXTRAS if importlib.util.find_spec(name) is None]


def missing_files(home: TctHome, entry: ModelEntry) -> list[str]:
    """The files that are absent or do not have their pinned size."""
    bad = []
    for file in entry.files:
        path = file_path(home, entry, file)
        if not path.is_file() or path.stat().st_size != file.size:
            bad.append(file.path)
    return bad


def installed(home: TctHome, entry: ModelEntry) -> bool:
    return not missing_files(home, entry)


def verify(home: TctHome, entry: ModelEntry) -> list[tuple[str, str]]:
    """Re-hash every file: a list of ``(path, problem)`` where the problem is ``missing`` or
    ``hash_mismatch``. Empty means every byte is the pinned one."""
    problems = []
    for file in entry.files:
        path = file_path(home, entry, file)
        if not path.is_file():
            problems.append((file.path, "missing"))
        elif sha256_of(path) != file.sha256:
            problems.append((file.path, "hash_mismatch"))
    return problems


def url_for(entry: ModelEntry, file: ModelFile, mirror: str | None) -> str:
    base = (mirror or DEFAULT_SOURCE).rstrip("/")
    return f"{base}/{file.source or f'{entry.repo}/resolve/{entry.revision}/{file.path}'}"


def pull(
    home: TctHome,
    entry: ModelEntry,
    mirror: str | None = None,
    progress: Callable[[str], None] | None = None,
) -> None:
    """Download the files that are not installed. Raise ``model_unavailable`` with a reason
    (``disk_full``, ``download_failed``, ``hash_mismatch``); a partial file is never kept.
    ``policy_locked`` when the machine policy forbids local inference (every download goes here)."""
    from telcontar.core import machinepolicy  # pydantic: this module stays stdlib at import

    machinepolicy.check_local_inference()
    for file in entry.files:
        target = file_path(home, entry, file)
        if target.is_file() and target.stat().st_size == file.size:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(target.parent).free
        if free < file.size + DISK_MARGIN:
            raise unavailable(
                "disk_full",
                entry,
                f"not enough disk for {file.path} ({free // 2**20} MB free, "
                f"{(file.size + DISK_MARGIN) // 2**20} MB needed)",
                "Free some space, or move the telcontar home with TCT_HOME.",
            )
        part = target.with_name(target.name + ".part")
        request = urllib.request.Request(
            url_for(entry, file, mirror), headers={"User-Agent": "telcontar"}
        )
        if progress:
            progress(f"{entry.key}: {file.path} ({file.size / 1e6:.0f} MB)")
        try:
            with urllib.request.urlopen(request, timeout=120) as response, part.open("wb") as out:
                shutil.copyfileobj(response, out, 1 << 20)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            _empty(part)
            raise unavailable(
                "download_failed",
                entry,
                f"could not download {file.path}: {exc}",
                "Check the network or the [models] mirror setting, then run the command again.",
            ) from exc
        if sha256_of(part) != file.sha256:
            _empty(part)
            raise unavailable(
                "hash_mismatch",
                entry,
                f"{file.path} does not have the pinned SHA-256: the file was not kept",
                "Check the mirror: it must serve the exact files of the pinned revision.",
            )
        part.replace(target)
