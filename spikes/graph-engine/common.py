"""What the three adapters share: the interface, CSV staging and the application-side BFS."""

from __future__ import annotations

import csv
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol

from projection import Projection

SEARCH_LIMIT = 20
ROW_LIMIT = 200
PATH_DEPTH = 4


class Adapter(Protocol):
    """The engine-neutral surface the spike measures (a subset of ``telcontar.core.graph``)."""

    name: str

    def create(self, projection: Projection, workdir: Path) -> None:
        """Bulk rebuild into an empty database, indexes included, then close it."""

    def create_incremental(self, projection: Projection, batch: int) -> None:
        """Same content, written through the upsert path in batches, then close."""

    def open(self, read_only: bool = False) -> None: ...
    def close(self) -> None: ...
    def reader(self) -> Adapter:
        """A handle for another thread of the same process."""

    def neighbourhood(self, node_id: str, depth: int) -> list[tuple[str, int]]:
        """Nodes within ``depth`` hops (any relation, any direction), nearest first, 200 rows."""

    def shortest_path(self, person: str, ku: str) -> int | None: ...
    def superseded_chain(self, document: str) -> list[tuple[str, int]]: ...
    def search(self, text: str) -> list[str]: ...
    def current_leads(self, work_package: str) -> list[str]: ...
    def current_folder(self, folder: str) -> list[str]: ...
    def doc_context(self, document: str) -> list[tuple[str, str]]: ...
    def who_decided(self, concept: str) -> list[tuple]: ...
    def edge_list(self) -> list[tuple[str, str]]: ...
    def upsert(self, key: tuple[str, str, str], rows: list[tuple]) -> None:
        """Insert or update the relations of one (type, source label, target label)."""

    def add_node(self, label: str, row: tuple) -> None: ...
    def refresh_search(self) -> None:
        """Make new text searchable, where the engine does not do it by itself."""

    def counts(self) -> tuple[int, int]: ...


def write_csv(path: Path, rows: Iterable[tuple]) -> None:
    """``None`` becomes an unquoted empty field, which both bulk loaders read as NULL."""
    with path.open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle, lineterminator="\n").writerows(rows)


def chunks(rows: list, size: int) -> Iterable[list]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


Neighbours = Callable[[list[str]], Iterable[Any]]


def bfs_neighbourhood(neighbours: Neighbours, start: str, depth: int) -> list[tuple[str, int]]:
    seen = {start: 0}
    frontier = [start]
    for level in range(1, depth + 1):
        found = [node for (node,) in neighbours(frontier) if node not in seen]
        frontier = list(dict.fromkeys(found))
        for node in frontier:
            seen[node] = level
        if not frontier:
            break
    del seen[start]
    ordered = sorted(seen.items(), key=lambda item: (item[1], item[0]))
    return ordered[:ROW_LIMIT]


def bfs_path_length(neighbours: Neighbours, source: str, target: str, limit: int) -> int | None:
    """Bidirectional BFS: grow the smaller side until the two sides meet."""
    if source == target:
        return 0
    sides = [{source: 0}, {target: 0}]
    fronts = [[source], [target]]
    depths = [0, 0]
    while depths[0] + depths[1] < limit and fronts[0] and fronts[1]:
        side = 0 if len(fronts[0]) <= len(fronts[1]) else 1
        depths[side] += 1
        found = []
        best = None
        for (node,) in neighbours(fronts[side]):
            if node in sides[side]:
                continue
            sides[side][node] = depths[side]
            found.append(node)
            if node in sides[1 - side]:
                length = depths[side] + sides[1 - side][node]
                best = length if best is None else min(best, length)
        if best is not None:
            return best if best <= limit else None
        fronts[side] = found
    return None
