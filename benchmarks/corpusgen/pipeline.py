"""Corpus definition, planning and rendering.

``build_plan`` is cheap and single-process: world, then base documents, then each phenomenon.
``render`` turns one :class:`DocSpec` into bytes plus its fragment manifest; it depends on
nothing but the spec, so rendering can run in any order and in several processes.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from benchmarks.corpusgen.model import DocSpec, Plan, World
from benchmarks.corpusgen.writers import WRITERS

POOR_WORDS = 30  # specs/knowledge-model.md: under 30 tokens of body text
MAX_PATH_CHARS = 140


class Phenomenon(Protocol):
    """A planted phenomenon: it edits the plan after the base documents are drawn."""

    name: str

    def reserve(self, total: int) -> int:
        """How many documents ``apply`` will add to a corpus of ``total`` documents."""

    def apply(self, plan: Plan) -> None:
        """Add or change documents, relations, bundles, ... and fill ``phenomena_summary``.

        Draw randomness from ``rng_for(plan.seed, plan.corpus, f"{self.name}:{plan.size}")``.
        """


@dataclass(frozen=True)
class Corpus:
    name: str
    profile: str
    sizes: dict[str, int]
    build_world: Callable[[int], World]
    base_documents: Callable[[World, int, str, int], list[DocSpec]]  # (world, seed, size, count)
    phenomena: list[Phenomenon] = field(default_factory=list)


def build_plan(corpus: Corpus, size: str, seed: int) -> Plan:
    if size not in corpus.sizes:
        raise ValueError(f"corpus {corpus.name!r} has sizes {sorted(corpus.sizes)}, not {size!r}")
    total = corpus.sizes[size]
    world = corpus.build_world(seed)
    reserved = sum(phenomenon.reserve(total) for phenomenon in corpus.phenomena)
    docs = corpus.base_documents(world, seed, size, total - reserved)
    plan = Plan(corpus.name, size, seed, world, docs, total)
    for phenomenon in corpus.phenomena:
        phenomenon.apply(plan)
    _check_plan(plan, total)
    return plan


def _check_plan(plan: Plan, total: int) -> None:
    if len(plan.docs) != total:
        raise ValueError(f"planned {len(plan.docs)} documents instead of {total}")
    keys = {doc.key for doc in plan.docs}
    if len(keys) != total:
        raise ValueError("document keys are not unique")
    folded: set[str] = set()
    for doc in plan.docs:
        if unicodedata.normalize("NFC", doc.path) != doc.path or len(doc.path) > MAX_PATH_CHARS:
            raise ValueError(f"path is not NFC or too long: {doc.path!r}")
        if "#" in doc.path:
            raise ValueError(f"'#' separates path and locator: {doc.path!r}")
        if doc.path.casefold() in folded:
            raise ValueError(f"two documents share the path {doc.path!r}")
        folded.add(doc.path.casefold())
    for extra in plan.clutter:
        if extra.path.casefold() in folded or len(extra.path) > MAX_PATH_CHARS:
            raise ValueError(f"clutter path is taken or too long: {extra.path!r}")
        folded.add(extra.path.casefold())


@dataclass(frozen=True)
class Fragment:
    locator: str
    words: int
    poor: bool
    merged_into: str | None  # for a poor fragment: the locator it merges into


@dataclass(frozen=True)
class Rendered:
    content_id: str
    size_bytes: int
    unit_locators: list[str]  # one per unit of the spec; empty when there is no text
    fragments: list[Fragment]

    @property
    def merged_count(self) -> int:
        """Fragments left once poor ones are merged."""
        rich = sum(not fragment.poor for fragment in self.fragments)
        return rich or min(len(self.fragments), 1)


def fragment_list(spec: DocSpec, locators: list[str]) -> list[Fragment]:
    words: dict[str, int] = {}
    for locator, unit in zip(locators, spec.units, strict=True):
        words[locator] = words.get(locator, 0) + unit.body_words()
    order = list(words)
    rich = [name for name in order if words[name] >= POOR_WORDS]
    fragments = []
    for index, name in enumerate(order):
        poor = words[name] < POOR_WORDS
        target = None
        if poor:
            # Merge into the next fragment; trailing poor ones fall back to the previous one.
            later = [other for other in order[index + 1 :] if other in rich]
            fallback = rich[-1] if rich else order[-1]
            target = later[0] if later else (fallback if fallback != name else None)
        fragments.append(Fragment(name, words[name], poor, target))
    return fragments


def render_bytes(spec: DocSpec) -> bytes:
    if spec.raw is not None:
        return spec.raw
    return WRITERS[spec.format].write(spec)


def _describe(spec: DocSpec, content_id: str, size: int) -> Rendered:
    if spec.expected_failure or spec.format == "png":
        return Rendered(content_id, size, [], [])
    locators = WRITERS[spec.format].locate(spec)
    return Rendered(content_id, size, locators, fragment_list(spec, locators))


def render(spec: DocSpec) -> tuple[bytes, Rendered]:
    data = render_bytes(spec)
    return data, _describe(spec, "sha256:" + hashlib.sha256(data).hexdigest(), len(data))


def describe_only(spec: DocSpec) -> Rendered:
    """The fragment manifest without writing the file.

    ``content_id`` is then a stand-in hashed from the content, not from file bytes.
    """
    content = dataclasses.asdict(spec)
    for name in ("key", "path", "copy_of", "fs_mtime", "raw"):
        del content[name]
    if spec.raw is not None:
        content["raw"] = hashlib.sha256(spec.raw).hexdigest()
    digest = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode())
    return _describe(spec, "sha256:" + digest.hexdigest(), 0)
