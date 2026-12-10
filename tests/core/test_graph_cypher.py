"""The allow-list checker: every fuzz string is refused for the right reason, every control passes,
and no refused statement reaches an engine."""

from __future__ import annotations

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.graph.cypher import check, tokenize
from tests.support.cypher_fuzz import ACCEPTED, REFUSED


def test_the_fuzz_list_has_at_least_fifty_strings() -> None:
    assert len(REFUSED) >= 50 and len({text for text, _ in REFUSED}) == len(REFUSED)


@pytest.mark.parametrize(("statement", "reason"), REFUSED)
def test_a_dangerous_statement_is_refused_for_its_reason(statement: str, reason: str) -> None:
    with pytest.raises(TctError) as caught:
        check(statement, limit=200)
    assert caught.value.code == ErrorCode.invalid_argument
    assert caught.value.data["reason"] == reason
    assert caught.value.hint


@pytest.mark.parametrize("statement", ACCEPTED)
def test_a_reading_statement_passes(statement: str) -> None:
    assert check(statement, limit=200).text


def test_a_limit_is_added_only_when_the_statement_has_none() -> None:
    added = check("MATCH (n) RETURN n;", limit=50)
    assert added.text == "MATCH (n) RETURN n LIMIT 51" and added.limit_added
    own = check("MATCH (n) RETURN n LIMIT 5", limit=50)
    assert own.text == "MATCH (n) RETURN n LIMIT 5" and not own.limit_added


def test_a_keyword_inside_a_string_or_after_a_dot_is_not_a_clause() -> None:
    kinds = [(t.kind, t.text) for t in tokenize("RETURN 'CREATE' AS s, n.set")]
    assert ("STRING", "CREATE") in kinds and ("WORD", "set") in kinds


def test_a_range_is_not_read_as_a_decimal_number() -> None:
    assert [t.text for t in tokenize("*1..3")] == ["*", "1", "..", "3"]


def test_a_quoted_name_cannot_be_called_to_dodge_the_function_list() -> None:
    with pytest.raises(TctError) as caught:
        check("MATCH (n) RETURN `anyFunction`(1)", limit=200)
    assert caught.value.data["reason"] == "unknown_function"
