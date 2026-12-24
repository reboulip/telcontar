"""Entity resolution: candidates for a name, never a merge. Recall on the synthetic people."""

from __future__ import annotations

from benchmarks.corpusgen.model import Person
from telcontar.core.graph.resolution import candidates

POOL = [
    ("p1", "Jean Dupont", []),
    ("p2", "Marie Curie", ["M. Sklodowska"]),
    ("p3", "Jeanne Durand", []),
]


def test_a_spelling_difference_is_a_candidate() -> None:
    found = candidates("Jean Dupond", POOL)
    assert [c.id for c in found][:1] == ["p1"] and found[0].rule == "token_set"


def test_initials_and_honorifics_find_the_person() -> None:
    assert candidates("J. Dupont", POOL)[0].rule == "initials"
    assert candidates("Mr Jean Dupont", POOL)[0].rule == "honorific"
    assert candidates("M. Dupont", POOL)[0].id == "p1"
    assert candidates("Mme Curie", POOL)[0].id == "p2"
    assert candidates("Frau Dupont", POOL)[0].id == "p1"


def test_accents_and_case_do_not_matter() -> None:
    assert candidates("JÉAN DUPONT", POOL)[0].id == "p1"


def test_an_alias_counts() -> None:
    assert candidates("Sklodowska", POOL)[0].id == "p2"


def test_a_stranger_has_no_candidate_and_the_list_is_capped() -> None:
    assert candidates("Zed Quux", POOL) == []
    many = [(f"x{i}", f"Anna Martin {i}", []) for i in range(20)]
    assert len(candidates("Anna Martin", many)) == 5


def test_every_surface_form_of_a_synthetic_person_finds_the_person() -> None:
    people = [
        Person("a", "Jean", "Dupont", "m", "pm", "Acme", "j@x", "1"),
        Person("b", "Claire", "Lefèvre", "f", "dev", "Acme", "c@x", "2"),
        Person("c", "Hans", "Weber", "m", "arch", "Acme", "h@x", "3", ("Herr Weber",)),
    ]
    pool = [(p.id, p.name, []) for p in people]
    for person in people:
        for form in person.variants():
            assert person.id in [c.id for c in candidates(form, pool)], form
