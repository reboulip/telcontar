"""The capitalisation benchmark: its measure and its name in the runner. The scenario itself runs
in ``tests/journeys/test_phase36_acceptance.py``."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest

from benchmarks import capitalisation
from benchmarks import run as runner


def row(path: str, disposition: str | None, decisions: int = 0) -> dict[str, Any]:
    proposal = None if disposition is None else {"disposition": disposition, "guard": None}
    return {"path": path, "proposal": proposal, "features": {"in_force_decisions": decisions}}


def test_the_score_counts_agreement_and_holders_sent_to_the_trash() -> None:
    classes = {"a": "reference", "b": "no_value", "c": "contextual", "d": "useful"}
    rows = [row("a", "reference"), row("b", "useful"), row("c", "no_value", 1), row("d", None)]
    found = capitalisation.score(rows, classes)
    assert (found["documents"], found["agreement"]) == (3, 0.333)
    assert found["holders_proposed_for_trash"] == 1
    assert found["confusion"]["no_value -> useful"] == 1


def test_the_runner_knows_the_capitalisation_name(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        runner.main(["capitalisation", "--help"])
    assert caught.value.code == 0 and "--base" in capsys.readouterr().out


def test_the_sample_is_the_same_each_time_and_balanced() -> None:
    classes = {f"{name}/{n}": name for name in capitalisation.VALUE_OF for n in range(30)}
    chosen = capitalisation.sample(classes, 60)
    assert chosen == capitalisation.sample(dict(reversed(classes.items())), 60)
    assert Counter(classes[path] for path in chosen) == dict.fromkeys(capitalisation.VALUE_OF, 15)
