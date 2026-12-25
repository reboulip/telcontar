"""The local stages of ``analyze``: tier-0 models run on this machine, routed by ``[routing]``.

* ``entities``: the person spans of a text, written next to its cached text for the egress policy.
  The whole text is read (every window): a partial sidecar would let a name through unmasked.
* ``classify`` (opt-in, ``classify = "local"``): the document type, written as a ``local_classifier``
  value. Its accuracy is measured by ``python -m benchmarks.run tier0``.

A stage whose model cannot run here falls back to the runtime with a warning (``routing.route``);
the stage then does nothing and the worklist goes to the runtime as usual. Local stages send no
text anywhere, so they write no egress row. numpy, onnxruntime and tokenizers load only when a
stage runs (through the factories below, which tests replace).
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from typing import Any

from telcontar.core.extraction.text import _cache_path  # pyright: ignore[reportPrivateUsage]
from telcontar.core.home import TctHome
from telcontar.core.inference.manifest import load_manifest
from telcontar.core.inference.routing import Route, route
from telcontar.core.safety import pii
from telcontar.core.userconfig import UserConfig

CLASSIFY_TASK = "document_type"
CATEGORY_TASK = "category"
CATEGORY_BUDGET = 256


def _entities(home: TctHome, key: str) -> Any:
    from telcontar.core.inference import gliner

    return gliner.entity_extractor(home, key)


def _classifier(home: TctHome, key: str) -> Any:
    from telcontar.core.inference import gliner

    return gliner.classifier(home, key)


# Tests replace these to inject fake models; nothing else does.
ENTITIES_FACTORY: Callable[[TctHome, str], Any] = _entities
CLASSIFIER_FACTORY: Callable[[TctHome, str], Any] = _classifier


class LocalStages:
    def __init__(self, home: TctHome, config: UserConfig) -> None:
        self.home = home
        self.entities_route: Route = route("entities", config, home)
        self.classify_route: Route = route("classify", config, home)
        self.warnings = [r.warning for r in (self.entities_route, self.classify_route) if r.warning]
        self._extractor: Any = None
        self._classifier: Any = None

    @property
    def runs_entities(self) -> bool:
        return self.entities_route.where == "local" and self.entities_route.model is not None

    @property
    def runs_classifier(self) -> bool:
        return self.classify_route.where == "local" and self.classify_route.model is not None

    def producer(self, task_route: Route) -> str:
        return load_manifest()[task_route.model or ""].producer

    def person_spans(self, kb: Any, content_id: str, text: str) -> bool:
        """Write the person sidecar of ``text`` unless it exists. True when the model ran."""
        path = _cache_path(kb, content_id).with_suffix(".pii.json")
        if not self.runs_entities or pii.load_person_spans(path) is not None:
            return False
        spans = self.people(text) or []
        pii.write_person_spans(path, spans, self.producer(self.entities_route))
        return True

    def people(self, text: str) -> list[tuple[int, int, float]] | None:
        """``(start, end, score)`` of each person named in ``text``; ``None`` without a model."""
        if not self.runs_entities:
            return None
        if self._extractor is None:
            self._extractor = ENTITIES_FACTORY(self.home, self.entities_route.model or "")
        found = self._extractor.extract(text, max_windows=sys.maxsize)
        return [(s.start, s.end, s.score) for s in found if s.kind == "person"]

    def category_path(
        self, text: str, tree: list[tuple[str, str, str | None]], beam: int = 3
    ) -> tuple[str, float] | None:
        """The most likely leaf of the taxonomy and its probability, or ``None`` without a model.
        ``tree`` is ``(id, name, parent)``. Level by level, the ``beam`` best paths are kept; the
        probability of a path is the product of its levels."""
        if not self.runs_classifier or not tree:
            return None
        if self._classifier is None:
            self._classifier = CLASSIFIER_FACTORY(self.home, self.classify_route.model or "")
        children: dict[str | None, list[tuple[str, str]]] = {}
        for category_id, name, parent in tree:
            children.setdefault(parent, []).append((category_id, name))
        paths: list[tuple[float, str | None]] = [(1.0, None)]
        while any(node in children for _, node in paths):
            grown: list[tuple[float, str | None]] = []
            for probability, node in paths:
                below = children.get(node)
                if not below:
                    grown.append((probability, node))
                    continue
                labels = [name for _, name in below]
                logits = self._classifier.classify(
                    text, CATEGORY_TASK, labels, budget=CATEGORY_BUDGET
                )
                top = max(logits)
                weights = [math.exp(v - top) for v in logits]
                total = sum(weights)
                grown += [
                    (probability * weight / total, category_id)
                    for (category_id, _), weight in zip(below, weights, strict=True)
                ]
            paths = sorted(grown, key=lambda p: p[0], reverse=True)[:beam]
        probability, best = paths[0]
        return str(best), probability

    def document_type(self, text: str, labels: list[str]) -> tuple[str, float] | None:
        """The most likely type and its probability, or ``None`` without a model or labels."""
        if not self.runs_classifier or not labels:
            return None
        if self._classifier is None:
            self._classifier = CLASSIFIER_FACTORY(self.home, self.classify_route.model or "")
        logits = self._classifier.classify(text, CLASSIFY_TASK, labels)
        top = max(logits)
        weights = [math.exp(v - top) for v in logits]
        best = max(range(len(labels)), key=lambda i: logits[i])
        return labels[best], weights[best] / sum(weights)
