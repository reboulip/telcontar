"""What this machine offers the tier-0 models: RAM, AVX2, free disk, a GPU (informative)."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Hardware:
    ram_mb: int | None
    avx2: bool | None
    """``None`` where it cannot be read (Windows, macOS): the models run without it, only slower."""
    disk_free_mb: int
    gpu: bool
    """An NVIDIA GPU is present. Tier 0 does not use it; this is information for tier 1."""


def _ram_mb() -> int | None:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Status(ctypes.Structure):
            _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD)] + [
                (name, ctypes.c_ulonglong)
                for name in (
                    "ullTotalPhys",
                    "ullAvailPhys",
                    "ullTotalPageFile",
                    "ullAvailPageFile",
                    "ullTotalVirtual",
                    "ullAvailVirtual",
                    "ullAvailExtendedVirtual",
                )
            ]

        status = Status(dwLength=ctypes.sizeof(Status))
        if not ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return int(status.ullTotalPhys // 2**20)
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2**20
    except (ValueError, OSError, AttributeError):
        return None


def _avx2() -> bool | None:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("flags"):
                return " avx2" in line
    except OSError:
        pass
    return None


def detect(where: Path) -> Hardware:
    """The hardware facts that decide which models to propose; ``where`` is the download folder."""
    existing = next((p for p in (where, *where.parents) if p.exists()), Path.cwd())
    return Hardware(
        ram_mb=_ram_mb(),
        avx2=_avx2(),
        disk_free_mb=shutil.disk_usage(existing).free // 2**20,
        gpu=shutil.which("nvidia-smi") is not None,
    )
