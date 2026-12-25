from __future__ import annotations

import pytest

from telcontar.core.naming import follows, placeholders, render

PATTERN = "{date:%Y-%m-%d} {type} - {title}"


def test_a_pattern_names_its_fields() -> None:
    assert placeholders(PATTERN) == ["date", "type", "title"]


@pytest.mark.parametrize(
    "pattern", ["plain name", "{title", "{Title}", "{title:%Y}", "{date:%H}", "a/{title}", "{}"]
)
def test_a_pattern_that_cannot_be_rendered_is_refused(pattern: str) -> None:
    with pytest.raises(ValueError):
        placeholders(pattern)


def test_render_cleans_values_and_cuts_the_stem() -> None:
    values = {"date": "2026-03-04T10:00:00Z", "type": "report", "title": "a/b: c"}
    assert render(PATTERN, values, ".pdf", None) == "2026-03-04 report - a-b- c.pdf"
    assert render("{title}", {"title": "abcdefgh"}, ".txt", 8) == "abcd.txt"


def test_render_is_none_when_a_field_is_missing_or_not_a_date() -> None:
    assert render(PATTERN, {"type": "report", "title": "t"}, ".pdf", None) is None
    assert render("{date:%Y}", {"date": "soon"}, ".pdf", None) is None


def test_a_number_added_by_a_collision_still_follows_the_convention() -> None:
    assert follows("a (b).pdf", "a (b).pdf") and follows("a (b) (2).pdf", "a (b).pdf")
    assert not follows("a (2) c.pdf", "a.pdf") and not follows("a (2).txt", "a.pdf")
