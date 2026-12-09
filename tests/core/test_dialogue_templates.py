"""The Cypher templates of the ``tct-dialogue`` skill: each one passes the read-only checker and
runs on both engines with the same rows. A template one engine cannot run is a failure here."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from telcontar.core.graph.cypher import check
from tests.support.graph import (
    ENGINES,
    World,
    add_knowledge,
    graph_store,
    make_world,
    require_engine,
)

SKILL = Path(__file__).parents[2] / "telcontar/plugin/skills/tct-dialogue/SKILL.md"


def templates() -> list[str]:
    return re.findall(r"```cypher\n(.+?)\n```", SKILL.read_text(encoding="utf-8"), re.S)


@pytest.fixture
def world(tmp_path: Path) -> World:
    built = make_world(tmp_path / "root")
    add_knowledge(built)
    return built


def test_the_skill_has_its_templates() -> None:
    assert len(templates()) >= 8


@pytest.mark.parametrize("cypher", templates())
def test_a_template_is_a_plain_read(cypher: str) -> None:
    check(cypher, limit=50)


def _plain(value: object) -> object:
    """A cell as the product shows it: a property that is NULL is left out (the collector does the same)."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in sorted(value.items()) if v is not None}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def run_all(world: World, tmp_path: Path, engine: str) -> list[list[tuple[object, ...]]]:
    require_engine(engine)
    store = graph_store(world, tmp_path / engine, engine)
    ids = ["C1", "K1", "K2", world.docs["charter"], "person:ada"]
    out = []
    try:
        for cypher in templates():
            _, rows = store.run(check(cypher, limit=50).text, {"ids": ids}, limit=51, timeout=5.0)
            out.append(sorted(tuple(repr(_plain(cell)) for cell in row) for row in rows))
        return out  # type: ignore[return-value]
    finally:
        store.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_every_template_runs_on_the_engine(world: World, tmp_path: Path, engine: str) -> None:
    results = run_all(world, tmp_path, engine)
    by_start = dict(zip((t.split("RETURN")[0] for t in templates()), results, strict=True))
    about = next(rows for q, rows in by_start.items() if "[:ABOUT]" in q)
    assert any("'K2'" in cell for row in about for cell in row)  # the unit about the concept
    newer = next(rows for q, rows in by_start.items() if "SUPERSEDES" in q)
    assert any(world.docs["plan"] in cell for row in newer for cell in row)


def test_both_engines_give_the_same_rows(world: World, tmp_path: Path) -> None:
    require_engine("relate")
    require_engine("ladybug")
    relate, ladybug = (run_all(world, tmp_path, name) for name in ENGINES)
    assert relate == ladybug
