"""The ventilation benchmark: its measure and its name in the runner. The scenario itself runs in
``tests/journeys/test_phase35_acceptance.py``."""

from __future__ import annotations

import pytest

from benchmarks import run as runner
from benchmarks import ventilation


def test_ami_is_one_for_the_same_groups_and_near_zero_for_unrelated_ones() -> None:
    truth = ["a"] * 30 + ["b"] * 30 + ["c"] * 30
    assert ventilation.ami(truth, [t.upper() for t in truth]) == pytest.approx(1.0)
    assert abs(ventilation.ami(truth, ["x", "y"] * 45)) < 0.05


def test_the_runner_knows_the_ventilation_name(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        runner.main(["ventilation", "--help"])
    assert caught.value.code == 0 and "--tier0" in capsys.readouterr().out
