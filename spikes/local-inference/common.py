"""Shared settings: ONNX Runtime sessions (2 threads, CPU only), tokenizers, paths."""

from __future__ import annotations

import resource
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
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def mem_available_mb() -> float:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / 1024
    return float("inf")
