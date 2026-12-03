"""Build an adapter by name. Engines are imported on demand so each process loads only its own."""

from __future__ import annotations

from pathlib import Path

ENGINES = ("ladybug", "duckpgq", "duckdb_sql", "sqlite", "relate")


def make(engine: str, directory: Path):
    if engine == "ladybug":
        from adapter_ladybug import LadybugAdapter

        return LadybugAdapter(directory)
    if engine in ("duckpgq", "duckdb_sql"):
        from adapter_duckdb import DuckDBAdapter

        return DuckDBAdapter(directory, pgq=engine == "duckpgq")
    if engine == "sqlite":
        from adapter_sqlite import SQLiteAdapter

        return SQLiteAdapter(directory)
    if engine == "relate":
        from adapter_relate import RelateAdapter

        return RelateAdapter(directory)
    raise ValueError(engine)
