"""The help skill names only what exists: labels of the app in each language, commands of ``tct``."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.main import get_command

from telcontar.agent.driver import SKILLS
from telcontar.cli.main import app

STRINGS = Path(__file__).parents[2] / "views" / "shared" / "strings"
SKILL = (SKILLS / "tct-help" / "SKILL.md").read_text(encoding="utf-8")
ROWS = [
    [cell.strip() for cell in line.strip("|").split("|")]
    for line in SKILL.splitlines()
    if line.startswith("| ") and not line.startswith("| To ")
]


@pytest.mark.parametrize(("column", "lang"), [(1, "en"), (2, "fr"), (3, "de")])
def test_every_label_is_one_of_the_app(column: int, lang: str) -> None:
    words = {
        text
        for path in STRINGS.glob(f"*.{lang}.json")
        for text in json.loads(path.read_text(encoding="utf-8")).values()
    }
    menu = set(json.loads((STRINGS / f"app.{lang}.json").read_text(encoding="utf-8")).values())
    for row in ROWS:
        labels = re.findall(r"\*\*(.+?)\*\*", row[column])
        assert labels and set(labels) <= words, (lang, set(labels) - words)
        assert labels[0] in menu


def test_every_command_exists() -> None:
    named = re.findall(r"`tct ([^`]+)`", SKILL)
    assert len(named) > 10
    for line in named:
        found = get_command(app)
        for word in line.split():
            if word.startswith("--"):
                assert any(word in p.opts for p in found.params), line
            else:
                found = getattr(found, "commands", {}).get(word)
                assert found is not None, line
