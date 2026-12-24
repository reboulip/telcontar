"""The graph of an open base: engine choice, read-only bases, a missing engine, close order."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.repository.base import KnowledgeBase, init_base, open_base
from telcontar.core.repository.kbtoml import update_kb_toml
from telcontar.core.userconfig import UserConfig, update_user_config
from tests.support.clock import FakeClock
from tests.support.graph import require_engine
from tests.support.repository import counter_ids


def open_kb(home: TctHome, root: Path) -> KnowledgeBase:
    return open_base(home, root, clock=FakeClock(), new_id=counter_ids().new, version="2.0.0-test")


@pytest.fixture
def base(tct_home: Path, tmp_path: Path) -> Path:
    root = tmp_path / "base"
    root.mkdir()
    init_base(TctHome(tct_home), root, clock=FakeClock(), new_id=counter_ids().new, version="t")
    return root


def test_the_default_engine_is_relate() -> None:
    assert UserConfig().graph.engine == "relate"


def test_an_open_base_serves_its_graph_and_closes_it(tct_home: Path, base: Path) -> None:
    require_engine("relate")
    kb = open_kb(TctHome(tct_home), base)
    kb.records.upsert("concept", "C1", {"pref_label": "One", "status": "proposed", "at": "x"})
    assert kb.graph.counts() == (1, 0)
    assert kb.graph.is_open
    kb.close()
    with pytest.raises(TctError):  # closed: no more work
        kb.graph.counts()


def test_the_engine_comes_from_config_toml(tct_home: Path, base: Path) -> None:
    require_engine("ladybug")
    home = TctHome(tct_home)
    update_user_config(home, {"graph": {"engine": "ladybug"}})
    kb = open_kb(home, base)
    try:
        kb.graph.rebuild()
        assert (kb.local_dir / "graph" / "ladybug.json").is_file()
        assert not (kb.local_dir / "graph" / "relate.json").exists()
    finally:
        kb.close()


def test_an_unknown_engine_in_config_toml_is_refused(tct_home: Path, base: Path) -> None:
    home = TctHome(tct_home)
    update_user_config(home, {"graph": {"engine": "neo4j"}})
    kb = open_kb(home, base)
    try:
        with pytest.raises(TctError) as caught:
            kb.graph.rebuild()
        assert caught.value.code == ErrorCode.config_invalid
    finally:
        kb.close()


def test_a_missing_engine_package_says_what_to_do(
    tct_home: Path, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "relate", None)  # an import now raises ImportError
    monkeypatch.delitem(sys.modules, "telcontar.core.graph.engine_relate", raising=False)
    kb = open_kb(TctHome(tct_home), base)
    try:
        with pytest.raises(TctError) as caught:
            kb.graph.rebuild()
        assert caught.value.code == ErrorCode.not_supported and caught.value.hint
    finally:
        kb.close()


def test_a_read_only_base_has_no_graph(tct_home: Path, base: Path) -> None:
    update_kb_toml(base / ".tct" / "kb.toml", {"schema": 2})
    kb = open_kb(TctHome(tct_home), base)
    try:
        assert kb.read_only
        with pytest.raises(TctError) as caught:
            kb.graph
        assert caught.value.code == ErrorCode.kb_read_only
    finally:
        kb.close()


def test_an_unreadable_store_is_set_aside_not_deleted(tct_home: Path, base: Path) -> None:
    require_engine("ladybug")
    home = TctHome(tct_home)
    update_user_config(home, {"graph": {"engine": "ladybug"}})
    kb = open_kb(home, base)
    folder = kb.local_dir / "graph" / "ladybug"
    folder.mkdir(parents=True)
    (folder / "graph.lbdb").write_bytes(b"this is not a database" * 100)
    try:
        assert kb.graph.counts() == (0, 0)  # opened empty, then rebuilt from the records
    finally:
        kb.close()
    aside = [p for p in (kb.local_dir / "graph").iterdir() if ".corrupt-" in p.name]
    assert len(aside) == 1 and (aside[0] / "graph.lbdb").read_bytes().startswith(b"this is not")
