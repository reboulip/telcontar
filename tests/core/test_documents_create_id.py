"""``DocumentRepository.create(doc_id=...)``: an id chosen in advance, so a replay finds it again."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import is_ulid
from tests.support.documents import SCAN_1, SCAN_2, Repos, content_id, make_repos

A, B = content_id("a"), content_id("b")
CHOSEN = "01JCHOSEN00000000000000AA"


@pytest.fixture
def repos(tmp_path: Path) -> Repos:
    return make_repos(tmp_path / "base")


def test_create_with_an_id_uses_that_id(repos: Repos) -> None:
    assert repos.docs.create("a.txt", A, scan=SCAN_1, doc_id=CHOSEN) == CHOSEN
    doc = repos.docs.get(CHOSEN)
    assert doc is not None and doc.path == "a.txt" and doc.content_id == A
    assert [doc_id for doc_id, _ in repos.docs.all()] == [CHOSEN]


def test_create_without_an_id_still_makes_a_ulid(repos: Repos) -> None:
    assert is_ulid(repos.docs.create("a.txt", A, scan=SCAN_1))


def test_an_id_already_in_use_is_refused_and_nothing_changes(repos: Repos) -> None:
    repos.docs.create("a.txt", A, scan=SCAN_1, doc_id=CHOSEN)
    lines = repos.lines("doc", CHOSEN)
    with pytest.raises(TctError) as caught:
        repos.docs.create("b.txt", B, scan=SCAN_2, doc_id=CHOSEN)
    assert caught.value.code == ErrorCode.invalid_argument
    assert repos.lines("doc", CHOSEN) == lines
    doc = repos.docs.get(CHOSEN)
    assert doc is not None and doc.path == "a.txt"


@pytest.mark.parametrize("bad", ["", 7, b"x"])
def test_an_id_that_is_not_a_non_empty_string_is_refused(repos: Repos, bad: object) -> None:
    with pytest.raises(TctError) as caught:
        repos.docs.create("a.txt", A, scan=SCAN_1, doc_id=bad)  # type: ignore[arg-type]
    assert caught.value.code == ErrorCode.invalid_argument
    assert list(repos.docs.all()) == []


def test_the_other_arguments_are_still_checked_first(repos: Repos) -> None:
    for kwargs in ({"path": "/abs.txt"}, {"content_id": "nope"}, {"scan": ""}):
        args = {"path": "a.txt", "content_id": A, "scan": SCAN_1, **kwargs}
        with pytest.raises(TctError) as caught:
            repos.docs.create(args["path"], args["content_id"], scan=args["scan"], doc_id=CHOSEN)
        assert caught.value.code == ErrorCode.invalid_argument
    assert repos.docs.get(CHOSEN) is None


def test_a_replay_that_checks_first_creates_the_document_once(repos: Repos) -> None:
    for _ in range(2):  # what the scanner does when it commits the same change twice
        if repos.docs.get(CHOSEN) is None:
            repos.docs.create("a.txt", A, scan=SCAN_1, doc_id=CHOSEN)
    assert len(repos.lines("doc", CHOSEN)) == 1
