"""The packaged manifest of tier-0 models (``models.toml``): what to download and how to check it.

Stdlib and pydantic only: ``tct models list`` and the routing read it without importing
``onnxruntime`` or ``numpy``.
"""

from __future__ import annotations

import functools
import tomllib
from importlib import resources
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ModelFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    source: str | None = None
    """``<repo>/resolve/<revision>/<file>``, for a file of another repository than the entry's."""
    size: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ModelEntry(BaseModel):
    """One pinned model. A file without a SHA-256 is not accepted."""

    model_config = ConfigDict(extra="forbid")

    key: str
    version: int = Field(ge=1)
    arch: Literal["gliner2-boundary", "gliner2-decide", "ppocr"]
    tasks: list[str]
    repo: str
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    licence: str
    publisher: str
    base_model: str
    base_publisher: str
    chinese_origin: bool
    quantisation: str
    provenance: str
    docs_per_s: float
    """Documents of 1,000 tokens per second; pages per second for ``ocr``."""
    ram_mb: int
    quality: str = ""
    """The measured quality, in one line (``""``: not measured). The setup wizard shows it."""
    files: list[ModelFile] = Field(min_length=1)
    labels: dict[str, str] = Field(default_factory=dict)
    """Model label -> the kind telcontar records (``person``, ``email``, ...)."""
    thresholds: dict[str, float] = Field(default_factory=dict)
    """Score floor per kind."""

    @field_validator("files")
    @classmethod
    def _unique_paths(cls, files: list[ModelFile]) -> list[ModelFile]:
        if len({f.path for f in files}) != len(files):
            raise ValueError("a file is listed twice")
        return files

    @property
    def producer(self) -> str:
        """The producer string recorded on every value this model writes."""
        return f"tct-tier0/{self.key}@{self.version}"

    @property
    def size_mb(self) -> float:
        return round(sum(f.size for f in self.files) / 1e6, 1)


def parse_manifest(text: str) -> dict[str, ModelEntry]:
    entries = [ModelEntry.model_validate(row) for row in tomllib.loads(text).get("model", [])]
    keys = [e.key for e in entries]
    if len(set(keys)) != len(keys):
        raise ValueError("a model key is listed twice")
    return {e.key: e for e in entries}


@functools.cache
def load_manifest() -> dict[str, ModelEntry]:
    text = resources.files("telcontar.core.inference").joinpath("models.toml").read_text("utf-8")
    return parse_manifest(text)


def model_for(task: str) -> ModelEntry | None:
    """The first manifest model that serves ``task``, or ``None`` (the task has no local model)."""
    return next((e for e in load_manifest().values() if task in e.tasks), None)
