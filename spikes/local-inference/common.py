"""Shared settings: ONNX Runtime sessions (2 threads, CPU only), tokenizers, paths."""

from __future__ import annotations

import sys
from pathlib import Path

import onnxruntime as ort
from tokenizers import Tokenizer

from fetch import load_models, model_path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = HERE / ".cache"
THREADS = 2


def session(path: Path) -> ort.InferenceSession:
    options = ort.SessionOptions()
    options.intra_op_num_threads = THREADS
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


class Files:
    """Paths of one pinned model of models.toml."""

    def __init__(self, key: str) -> None:
        self.model = load_models()[key]
        self.key = key

    def __call__(self, suffix: str) -> Path:
        for entry in self.model["files"]:
            if entry["path"].endswith(suffix):
                return model_path(self.model, entry["path"])
        raise KeyError(f"{self.key}: no file ending in {suffix}")

    def tokenizer(self) -> Tokenizer:
        tok = Tokenizer.from_file(str(self("tokenizer.json")))
        tok.no_padding()
        tok.no_truncation()
        return tok

    def size_mb(self) -> float:
        return round(sum(e["size"] for e in self.model["files"]) / 1e6, 1)


def peak_rss_mb() -> float:
    if sys.platform == "win32":
        return round(_windows_peak_working_set() / 2**20, 1)
    import resource

    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def mem_available_mb() -> float:
    if sys.platform == "win32":
        return _windows_available_memory() / 2**20
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / 1024
    return float("inf")


def _windows_peak_working_set() -> int:
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (name, ctypes.c_size_t)
            for name in (
                "PeakWorkingSetSize",
                "WorkingSetSize",
                "QuotaPeakPagedPoolUsage",
                "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage",
                "QuotaNonPagedPoolUsage",
                "PagefileUsage",
                "PeakPagefileUsage",
            )
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    query = kernel32.K32GetProcessMemoryInfo
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    counters = Counters(cb=ctypes.sizeof(Counters))
    if not query(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return counters.PeakWorkingSetSize


def _windows_available_memory() -> int:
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
    if not ctypes.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx(
        ctypes.byref(status)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return status.ullAvailPhys
