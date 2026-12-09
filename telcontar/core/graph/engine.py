"""What the store needs from a graph engine. Both engines run Cypher on a property graph; the
dialect differences (``type(r)`` against ``label(r)``, the shortest-path syntax) stay inside the
two ``engine_*`` modules.

Every method is called on the store's engine thread, never from two threads at once.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Protocol

from telcontar.core.graph.projection import RelKey, Row

BATCH = 5000


def chunks(rows: Sequence[Row], size: int = BATCH) -> Iterator[Sequence[Row]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


class Engine(Protocol):
    name: str

    def open(self, directory: Path) -> None: ...

    def close(self) -> None: ...

    def version(self) -> str: ...

    def reset(self) -> None:
        """Empty the graph and create its schema. Never deletes a file."""

    def create_nodes(self, label: str, rows: Sequence[Row]) -> None: ...

    def create_rels(self, key: RelKey, rows: Sequence[Row]) -> None: ...

    def upsert_nodes(self, label: str, rows: Sequence[Row]) -> None: ...

    def upsert_rels(self, key: RelKey, rows: Sequence[Row]) -> None: ...

    def delete_rels_starting(self, prefix: str) -> None:
        """Delete the relations whose id starts with ``prefix``."""

    def flush(self) -> None: ...

    def run(
        self, cypher: str, params: dict[str, Any], timeout: float | None, limit: int | None
    ) -> tuple[list[str], list[list[Any]]]:
        """``(columns, rows)``; at most ``limit`` rows are read. Nodes, relationships and paths
        come back as plain dicts (``_type`` is ``node``, ``relationship`` or ``path``)."""

    def explain(self, cypher: str) -> str | None:
        """``r``, ``w``, ``rw`` or ``s`` (read, write, both, schema), without running the query;
        ``None`` if the engine cannot say."""

    def counts(self) -> tuple[int, int]: ...

    def dump(self) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
        """Every node and relation as sorted tuples, to compare two graphs."""
