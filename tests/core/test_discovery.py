"""The discovery sampler: size, zones, reasons, determinism and the stop criterion."""

from __future__ import annotations

from telcontar.core.discovery import (
    Doc,
    digest,
    draw,
    population,
    round_size,
    stop_state,
    zone_depth,
    zones_report,
)


def docs(*paths: str, size: int = 10) -> list[Doc]:
    return [Doc(f"d{i}", p, f"sha256:{p}", size + i) for i, p in enumerate(paths)]


def test_round_size_is_the_ratio_capped_and_never_beyond_what_is_left() -> None:
    assert round_size(200, 0.10, 30, 200) == 20
    assert round_size(1000, 0.10, 30, 1000) == 30  # the cap
    assert round_size(3, 0.10, 30, 3) == 1  # at least one
    assert round_size(200, 0.10, 30, 4) == 4  # only 4 left


def test_one_document_per_content_and_copies_are_counted() -> None:
    items = [
        Doc("a", "x/one.txt", "c1", 1),
        Doc("b", "y/two.txt", "c1", 1),
        Doc("c", "z.txt", "c2", 1),
    ]
    unique, copies = population(items)
    assert [d.doc_id for d in unique] == ["a", "c"] and copies == {"c1": 2, "c2": 1}


def test_every_zone_gets_a_pick_first_and_ties_go_by_path() -> None:
    items = docs("a/1.txt", "a/2.txt", "b/1.txt", "c/1.pdf")
    first = draw(items, set(), 3, {})
    assert {p["zone"] for p in first} == {"a", "b", "c"}
    assert all(p["reason"] in ("zone", "pivot", "outlier", "fill") for p in first)
    assert draw(items, set(), 3, {}) == first  # deterministic


def test_a_pivot_and_the_rarest_format_are_picked_and_explained() -> None:
    items = docs("a/0.xlsx", "a/1.txt", "a/2.txt", "a/3.txt")  # the zone pick is the largest file
    picks = draw(items, set(), 3, {items[1].content_id: 4})
    reasons = {p["reason"]: p for p in picks}
    assert reasons["pivot"]["detail"] == "4 copies"
    assert reasons["outlier"]["detail"] == ".xlsx"


def test_nothing_is_picked_twice_across_rounds() -> None:
    items = docs(*[f"{z}/{i}.txt" for z in "ab" for i in range(4)])
    taken: set[str] = set()
    seen: list[str] = []
    while True:
        picks = draw(items, taken, 3, {})
        if not picks:
            break
        seen += [p["doc_id"] for p in picks]
        taken |= {p["doc_id"] for p in picks}
    assert sorted(seen) == sorted(d.doc_id for d in items)


def test_zones_go_deeper_when_one_folder_holds_nearly_everything() -> None:
    flat = docs(*[f"big/s{i % 3}/{i}.txt" for i in range(20)], "other/1.txt")
    assert zone_depth(flat) == 2
    assert zone_depth(docs("a/1.txt", "b/1.txt")) == 1
    assert zone_depth(docs(*[f"big/{i}.txt" for i in range(20)], "o/1.txt")) == 1  # no sub-folders


def test_the_stop_needs_coverage_stability_and_the_users_agreement() -> None:
    items = docs("a/1.txt", "b/1.txt")
    done = {"doc_id": "d0", "state": "read"}
    other = {"doc_id": "d1", "state": "read"}
    hypotheses = [{"id": "h1", "status": "hypothesis", "statement": "A plan."}]
    rounds = [
        {"picks": [done], "digest_at_start": digest([])},
        {"picks": [other], "digest_at_start": digest(hypotheses)},
    ]
    zones = zones_report(items, {"d0", "d1"})
    assert stop_state(zones, rounds, hypotheses, False)["done"] is False  # not agreed
    assert stop_state(zones, rounds, hypotheses, True)["done"] is True
    changed = [{**hypotheses[0], "statement": "A different plan."}]
    assert stop_state(zones, rounds, changed, True)["stable"] is False  # the round moved a belief
    assert stop_state(zones, rounds[:1], hypotheses, True)["stable"] is False  # one round only
    half = zones_report(items, {"d0"})
    assert stop_state(half, rounds, hypotheses, True)["uncovered"] == ["b"]
    unread = [
        rounds[0],
        {"picks": [{"doc_id": "d1", "state": "picked"}], "digest_at_start": digest(hypotheses)},
    ]
    assert stop_state(zones, unread, hypotheses, True)["stable"] is False  # last round still open


def test_the_digest_ignores_case_and_spacing_but_not_status() -> None:
    a = [{"id": "h1", "status": "hypothesis", "statement": "Hello   World"}]
    assert digest(a) == digest([{**a[0], "statement": "hello world"}])
    assert digest(a) != digest([{**a[0], "status": "refuted"}])
