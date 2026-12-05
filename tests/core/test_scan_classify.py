"""``classify``: every branch of the file-axis classification, with no file system."""

from __future__ import annotations

import unicodedata

from telcontar.core.state.classify import OPS, Change, Observed, Tracked, classify

A, B, C = "sha256:" + "a" * 64, "sha256:" + "b" * 64, "sha256:" + "c" * 64


def doc(doc_id: str, path: str, content: str, *, missing: bool = False, ignored: bool = False):
    return Tracked(doc_id, path, content, missing=missing, ignored=ignored)


def file(path: str, content: str, size: int = 1) -> Observed:
    return Observed(path, content, size)


def ops(changes: list[Change]) -> dict[str, tuple[str, str | None]]:
    """``{path: (op, doc_id)}``."""
    return {change.path: (change.op, change.doc_id) for change in changes}


def test_nothing_in_nothing_out() -> None:
    assert classify([], []) == []


def test_the_ops_are_the_documented_ones() -> None:
    assert set(OPS) == {"unchanged", "modified", "present", "moved", "new", "missing"}


def test_a_file_at_the_path_of_a_live_document_is_unchanged_or_modified() -> None:
    changes = classify(
        [doc("d1", "a.txt", A), doc("d2", "b.txt", B)],
        [file("a.txt", A), file("b.txt", C, size=7)],
    )
    assert ops(changes) == {"a.txt": ("unchanged", "d1"), "b.txt": ("modified", "d2")}
    modified = next(change for change in changes if change.op == "modified")
    assert (modified.content_id, modified.size) == (C, 7)


def test_an_unknown_file_is_new_and_has_no_document_yet() -> None:
    [change] = classify([], [file("fresh.txt", A, size=3)])
    assert change == Change("new", "fresh.txt", None, A, 3, None)


def test_a_live_document_without_a_file_is_missing() -> None:
    [change] = classify([doc("d1", "gone.txt", A)], [])
    assert change == Change("missing", "gone.txt", "d1", A, None, None)


def test_a_missing_document_without_a_file_gets_no_new_change() -> None:
    assert classify([doc("d1", "gone.txt", A, missing=True)], []) == []


def test_ignored_documents_get_no_change() -> None:
    tracked = [doc("d1", "old/a.txt", A, ignored=True), doc("d2", "old/b.txt", B, ignored=True)]
    assert classify(tracked, []) == []
    # even when the same content shows up elsewhere: an ignored document is not a candidate
    assert ops(classify(tracked, [file("new/a.txt", A)])) == {"new/a.txt": ("new", None)}


def test_a_missing_document_whose_file_is_back_at_its_own_path_is_present() -> None:
    [change] = classify([doc("d1", "a.txt", A, missing=True)], [file("a.txt", A)])
    assert (change.op, change.doc_id, change.from_path) == ("present", "d1", None)


def test_a_missing_document_whose_path_now_holds_other_bytes_is_modified() -> None:
    [change] = classify([doc("d1", "a.txt", A, missing=True)], [file("a.txt", B)])
    assert (change.op, change.doc_id, change.content_id) == ("modified", "d1", B)


def test_the_latest_of_several_missing_documents_at_a_path_takes_the_file() -> None:
    tracked = [doc("d1", "a.txt", A, missing=True), doc("d2", "a.txt", B, missing=True)]
    assert ops(classify(tracked, [file("a.txt", B)])) == {"a.txt": ("present", "d2")}


def test_a_live_document_wins_the_path_over_a_missing_one() -> None:
    tracked = [doc("d1", "a.txt", A, missing=True), doc("d2", "a.txt", B)]
    assert ops(classify(tracked, [file("a.txt", B)])) == {"a.txt": ("unchanged", "d2")}


def test_a_missing_document_that_reappears_elsewhere_is_moved() -> None:
    [change] = classify([doc("d1", "old/a.txt", A, missing=True)], [file("new/a.txt", A)])
    assert (change.op, change.doc_id, change.path, change.from_path) == (
        "moved",
        "d1",
        "new/a.txt",
        "old/a.txt",
    )


def test_unique_content_at_a_new_path_is_a_move_and_leaves_no_missing() -> None:
    changes = classify([doc("d1", "inbox/a.txt", A)], [file("archive/a.txt", A, size=9)])
    assert changes == [Change("moved", "archive/a.txt", "d1", A, 9, "inbox/a.txt")]


def test_a_copy_is_new_and_the_original_stays_unchanged() -> None:
    changes = classify([doc("d1", "a.txt", A)], [file("a.txt", A), file("copy of a.txt", A)])
    assert ops(changes) == {"a.txt": ("unchanged", "d1"), "copy of a.txt": ("new", None)}


def test_one_of_two_duplicates_that_moves_leaves_the_other_unchanged() -> None:
    tracked = [doc("d1", "x/a.txt", A), doc("d2", "y/a.txt", A)]
    changes = classify(tracked, [file("x/a.txt", A), file("z/a.txt", A)])
    assert ops(changes) == {"x/a.txt": ("unchanged", "d1"), "z/a.txt": ("moved", "d2")}
    assert next(c for c in changes if c.op == "moved").from_path == "y/a.txt"


def test_pairing_prefers_the_same_file_name() -> None:
    tracked = [doc("d1", "a/x.txt", A), doc("d2", "b/y.txt", A)]
    files = [file("c/x.txt", A), file("d/y.txt", A)]
    got = {c.path: c.from_path for c in classify(tracked, files)}
    assert got == {"c/x.txt": "a/x.txt", "d/y.txt": "b/y.txt"}  # lexical order would cross them


def test_pairing_then_prefers_the_same_parent_folder() -> None:
    tracked = [doc("d1", "inbox/one.txt", A), doc("d2", "outbox/two.txt", A)]
    files = [file("elsewhere/other.txt", A), file("inbox/renamed.txt", A)]
    got = {c.path: c.from_path for c in classify(tracked, files)}
    assert got == {"inbox/renamed.txt": "inbox/one.txt", "elsewhere/other.txt": "outbox/two.txt"}


def test_pairing_falls_back_to_lexical_order() -> None:
    tracked = [doc("d1", "p/one.txt", A), doc("d2", "q/two.txt", A)]
    files = [file("s/beta.txt", A), file("r/alpha.txt", A)]
    got = {c.path: c.from_path for c in classify(tracked, files)}
    assert got == {"r/alpha.txt": "p/one.txt", "s/beta.txt": "q/two.txt"}


def test_surplus_files_of_a_content_are_new_and_surplus_documents_are_missing() -> None:
    changes = classify([doc("d1", "a.txt", A)], [file("b.txt", A), file("c.txt", A)])
    assert ops(changes) == {"b.txt": ("moved", "d1"), "c.txt": ("new", None)}
    changes = classify([doc("d1", "a.txt", A), doc("d2", "b.txt", A)], [file("c.txt", A)])
    assert ops(changes) == {"c.txt": ("moved", "d1"), "b.txt": ("missing", "d2")}


def test_a_case_only_rename_is_a_move() -> None:
    changes = classify([doc("d1", "Docs/Report.txt", A)], [file("Docs/report.txt", A)])
    assert changes == [Change("moved", "Docs/report.txt", "d1", A, 1, "Docs/Report.txt")]


def test_paths_that_differ_only_by_unicode_form_are_paired_as_a_move() -> None:
    nfc = unicodedata.normalize("NFC", "Caf\N{LATIN SMALL LETTER E WITH ACUTE}.txt")
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfc != nfd
    [change] = classify([doc("d1", nfc, A)], [file(nfd, A)])
    assert (change.op, change.path, change.from_path) == ("moved", nfd, nfc)


def test_swapping_two_names_reads_as_two_modifications() -> None:
    tracked = [doc("d1", "a.txt", A), doc("d2", "b.txt", B)]
    changes = classify(tracked, [file("a.txt", B), file("b.txt", A)])
    assert ops(changes) == {"a.txt": ("modified", "d1"), "b.txt": ("modified", "d2")}


def test_empty_files_share_a_content_and_stay_separate_documents() -> None:
    empty = "sha256:" + "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    changes = classify([], [file("a.txt", empty, 0), file("b.txt", empty, 0)])
    assert [c.op for c in changes] == ["new", "new"]


def test_a_protected_path_is_never_missing_and_never_paired() -> None:
    tracked = [doc("d1", "vault/a.txt", A), doc("d2", "open/b.txt", B)]

    def protected(path: str) -> bool:
        return path.startswith("vault/")

    changes = classify(tracked, [file("elsewhere/a.txt", A)], protected)
    # d1 is not judged (not missing, not the origin of a move): the file is new, d2 is missing
    assert ops(changes) == {"elsewhere/a.txt": ("new", None), "open/b.txt": ("missing", "d2")}


def test_a_protected_document_that_still_has_its_file_is_judged_as_usual() -> None:
    changes = classify([doc("d1", "vault/a.txt", A)], [file("vault/a.txt", B)], lambda path: True)
    assert ops(changes) == {"vault/a.txt": ("modified", "d1")}


def test_the_result_is_sorted_and_does_not_depend_on_the_input_order() -> None:
    tracked = [doc("d3", "c.txt", C), doc("d1", "a.txt", A), doc("d2", "b.txt", B)]
    files = [file("z.txt", "sha256:" + "d" * 64), file("a.txt", A), file("b.txt", C)]
    forward = classify(tracked, files)
    assert forward == classify(list(reversed(tracked)), list(reversed(files)))
    assert [(c.path, c.op) for c in forward] == sorted((c.path, c.op) for c in forward)
