"""Knowledge unit rules that need no base: types, contradiction ids, validity."""

from __future__ import annotations

from telcontar.core.graph.ku import COMMON_KU_TYPES, contradiction_id, ku_types, validity_of


def test_a_profile_adds_types_and_cannot_remove_the_common_ones() -> None:
    types = ku_types(["risk", "decision", "architecture_principle"])
    assert types[: len(COMMON_KU_TYPES)] == list(COMMON_KU_TYPES)
    assert types[-2:] == ["risk", "architecture_principle"] and len(types) == len(set(types))


def test_a_pair_has_one_id_whatever_the_order() -> None:
    assert contradiction_id("b", "a") == contradiction_id("a", "b") == "a|b"


def test_validity_is_replaced_then_contradicted_then_in_force() -> None:
    assert validity_of({"replaced_by": "x"}, {"k"}, "k") == "replaced"
    assert validity_of({}, {"k"}, "k") == "contradicted"
    assert validity_of({}, set(), "k") == "in_force"
