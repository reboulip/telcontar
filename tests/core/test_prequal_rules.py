"""The pure rules of the L1 pre-qualification: dates, titles, placeholders, confidence, level."""

from __future__ import annotations

import pytest

from telcontar.core.provenance import DEFAULT_WEIGHTS, FieldSource
from telcontar.core.state import PREQUAL_PRODUCER, level
from telcontar.core.state.prequal import (
    CONFIDENCE,
    PRODUCER,
    Deduction,
    deduce_from_embedded,
    deduce_from_location,
    field_value,
    find_date,
    folder_date,
    folder_title,
    is_generic_title,
    is_placeholder,
    strip_dates,
    title_from_name,
)

FILENAME, PATH, EMBEDDED = FieldSource.filename, FieldSource.path, FieldSource.embedded


def as_tuples(deductions: list[Deduction]) -> list[tuple[str, str, str]]:
    return [(d.name, d.value, d.source.value) for d in deductions]


# -- the contract ----------------------------------------------------------------------------------


def test_the_producer_is_the_one_the_level_rule_checks() -> None:
    assert PRODUCER == PREQUAL_PRODUCER == "tct-prequal@1"


def test_the_confidence_table_is_the_one_of_the_decision() -> None:
    assert dict(CONFIDENCE) == {
        (FILENAME, "date"): 0.6,
        (FILENAME, "title"): 0.5,
        (PATH, "date"): 0.5,
        (PATH, "title"): 0.4,
        (EMBEDDED, "title"): 0.8,
        (EMBEDDED, "author"): 0.7,
        (EMBEDDED, "date"): 0.8,
    }
    assert Deduction("title", "x", PATH).confidence == 0.4
    assert Deduction("date", "2026", FILENAME).confidence == 0.6


def test_every_deduction_the_rules_can_make_has_a_confidence() -> None:
    for source in (FILENAME, PATH, EMBEDDED):
        assert source in DEFAULT_WEIGHTS
    made = deduce_from_location(
        "Projet Alpha 2026/03/2026-03-14 Rapport.docx"
    ) + deduce_from_embedded({"title": "T", "author": "A", "created": "2026-03-14T09:00:00Z"})
    assert made and all(0 < d.confidence <= 1 for d in made)


def test_a_field_value_carries_the_basis_of_the_content_and_no_profile() -> None:
    content = "sha256:" + "ab" * 32
    value = field_value(
        Deduction("date", "2026-03", FILENAME), content_id=content, at="2026-12-05T09:00:00.000Z"
    )
    assert (value.value, value.source, value.confidence) == ("2026-03", FILENAME, 0.6)
    assert value.producer == "tct-prequal@1" and value.evidence == []
    assert value.basis.content_id == content
    assert (
        value.basis.profile_version,
        value.basis.taxonomy_version,
        value.basis.prompt_version,
    ) == (None, None, None)


# -- dates -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-03-14", "2026-03-14"),
        ("2026_03_14 minutes", "2026-03-14"),
        ("2026.03.14", "2026-03-14"),
        ("20260314 Note", "2026-03-14"),
        ("a2026-03-14b", "2026-03-14"),
        ("IMG_20260314_093000", "2026-03-14"),
        ("14.03.2026 Facture", "2026-03-14"),
        ("25-12-2025", "2025-12-25"),
        ("03-14-2026", "2026-03-14"),  # 14 cannot be a month: month first
        ("11-11-2026", "2026-11-11"),  # both numbers equal: no ambiguity
        ("03-04-2026", "2026"),  # 3 April or March 4th: only the year is certain
        ("2026-03", "2026-03"),
        ("report 2026_03", "2026-03"),
        ("2026-02-31", "2026-02"),  # no such day: the month stays
        ("2026-13-01", "2026"),  # no such month: the year stays
        ("Budget 2026", "2026"),
        ("1987 census", "1987"),
        ("2026-03-14 and 2025-01-01", "2026-03-14"),  # the leftmost of the most precise
        ("2027, then 2026-03-14", "2026-03-14"),  # the most precise first
    ],
)
def test_find_date_reads_the_most_precise_date_a_name_states(text: str, expected: str) -> None:
    assert find_date(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "report",
        "1234",
        "20260314093000",  # a 14-digit stamp: nothing is read from the middle of a long number
        "2026031",
        "12345678",
        "1850 census",  # outside 1900-2099
        "IMG_1234",
    ],
)
def test_find_date_finds_nothing_in_names_without_a_date(text: str) -> None:
    assert find_date(text) is None


def test_a_bare_year_is_read_wherever_it_stands() -> None:
    assert find_date("v2000.1") == "2000"  # accepted noise: a year-sized number


def test_strip_dates_removes_every_date_token() -> None:
    assert strip_dates("2026-03-14_note_2025").split() == ["_note_"]
    assert strip_dates("14.03.2026 Facture 2026-03").split() == ["Facture"]
    assert strip_dates("no date here") == "no date here"


# -- titles ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("contract-alpha_v2", "contract alpha"),
        ("2026-03-14_contract-alpha", "contract alpha"),
        ("Rapport mensuel - 2026-03", "Rapport mensuel"),
        ("Plan de projet v1.2 final", "Plan de projet"),
        ("Plan de projet version 3", "Plan de projet"),
        ("Plan de projet rev 2", "Plan de projet"),
        ("report_final_v3", "report"),
        ("Rapport - Entwurf", "Rapport"),
        ("Projet_Alpha_brouillon", "Projet Alpha"),
        ("Budget 2026 - Copie (2)", "Budget"),
        ("Budget - Copy", "Budget"),
        ("Copy of Budget", "Budget"),
        ("Kopie von Angebot", "Angebot"),
        ("Copie de Facture EDF", "Facture EDF"),
        ("notes - Copy - Copy", "notes"),
        ("Report copy 2", "Report"),
        ("Meeting notes (3)", "Meeting notes"),
        ("Dr. Smith letter", "Dr. Smith letter"),
        ("20260314 Note de frais", "Note de frais"),
        ("Resume_Projet_Alpha", "Resume Projet Alpha"),
        ("tax return 2025", "tax return"),
        ("README", "README"),
    ],
)
def test_title_from_name_strips_dates_versions_and_copy_markers(name: str, title: str) -> None:
    assert title_from_name(name) == title


@pytest.mark.parametrize(
    "name",
    [
        "IMG_1234",
        "IMG_20260314_093000",
        "DSC00012",
        "Doc1",
        "Document1",
        "document",
        "scan",
        "Scan 3",
        "Scan 2026-03-14",
        "scanned_0001",
        "Untitled",
        "Unbenannt 2",
        "Sans titre",
        "Nouveau document",
        "Copy of Document",
        "Screenshot 2026-03-14 at 10.15.30",
        "Capture d'écran 2026-03-14",
        "3f2a1b4c5d6e7f809a0b1c2d3e4f5a6b",
        "2026-03-14",
        "(2)",
        "v3",
        "final",
        "a",
        "12-34",
        "",
    ],
)
def test_a_generic_name_gives_no_title(name: str) -> None:
    assert title_from_name(name) is None


def test_is_generic_title_is_about_the_whole_name() -> None:
    assert is_generic_title("IMG 1234") and is_generic_title("Doc1")
    assert not is_generic_title("Image processing notes")
    assert not is_generic_title("Document management policy")


# -- the file name and the folders ----------------------------------------------------------------


def test_the_file_name_gives_a_title_and_a_date() -> None:
    assert as_tuples(deduce_from_location("2026-03-14_contract-alpha_v2.docx")) == [
        ("title", "contract alpha", "filename"),
        ("date", "2026-03-14", "filename"),
    ]


def test_a_name_with_no_extension_keeps_a_dotted_date() -> None:
    assert as_tuples(deduce_from_location("notes 2026.03.14")) == [
        ("title", "notes", "filename"),
        ("date", "2026-03-14", "filename"),
    ]
    assert as_tuples(deduce_from_location("notes 2026.03.14.txt"))[1] == (
        "date",
        "2026-03-14",
        "filename",
    )


def test_the_folders_fill_in_what_the_file_name_does_not_say() -> None:
    assert as_tuples(deduce_from_location("Contrat Dupont 2026/scan.pdf")) == [
        ("title", "Contrat Dupont", "path"),
        ("date", "2026", "path"),
    ]
    assert as_tuples(deduce_from_location("Projets/Alpha 2025-06/IMG_2.jpg")) == [
        ("title", "Alpha", "path"),
        ("date", "2025-06", "path"),
    ]


def test_the_file_name_beats_the_folders_field_by_field() -> None:
    got = as_tuples(deduce_from_location("Contrat Dupont 2026/2025-12-24 Avenant.pdf"))
    assert got == [("title", "Avenant", "filename"), ("date", "2025-12-24", "filename")]
    # a title from the name and a date from the folder: one source per field
    assert as_tuples(deduce_from_location("2026/03/note.txt")) == [
        ("title", "note", "filename"),
        ("date", "2026-03", "path"),
    ]


def test_there_is_never_more_than_one_deduction_per_field() -> None:
    for rel in (
        "Contrat 2026/Contrat 2025-01-02.pdf",
        "2026/03/2026-04-05 x.txt",
        "a/b/c/d.txt",
        "Alpha/Beta 2026/Gamma 2025.txt",
    ):
        names = [d.name for d in deduce_from_location(rel)]
        assert len(names) == len(set(names)), rel


def test_a_file_at_the_root_has_no_path_deduction() -> None:
    assert deduce_from_location("scan.pdf") == []
    assert deduce_from_location("IMG_1234.jpg") == []
    assert deduce_from_location("") == []


def test_a_year_folder_followed_by_a_month_folder_reads_year_and_month() -> None:
    assert folder_date(["Documents", "2026", "03"]) == "2026-03"
    assert folder_date(["2026", "13"]) == "2026"  # not a month
    assert folder_date(["2026", "3"]) == "2026"  # months are two digits
    assert folder_date(["2026 Taxes", "03"]) == "2026"  # a named folder is not a bare year
    assert folder_date(["x 2026-05"]) == "2026-05"
    assert folder_date(["2025", "Archive 2026-01"]) == "2026-01"  # the deepest one with a date
    assert folder_date(["Famille", "Banque"]) is None
    assert folder_date([]) is None


def test_a_folder_title_skips_dates_and_structure_words() -> None:
    assert folder_title(["Documents", "Contrat Dupont", "2026", "scans"]) == "Contrat Dupont"
    assert folder_title(["scans", "2026"]) is None
    assert folder_title(["Documents", "Downloads"]) is None
    assert folder_title(["Projet Alpha", "Mes Documents"]) == "Projet Alpha"
    assert folder_title([]) is None


def test_the_rules_ignore_a_leading_or_doubled_slash_and_keep_folder_names() -> None:
    assert as_tuples(deduce_from_location("a//Projet Beta/scan.pdf")) == [
        ("title", "Projet Beta", "path")
    ]


# -- embedded metadata -----------------------------------------------------------------------------


def test_embedded_title_author_and_the_date_of_creation_are_deduced() -> None:
    embedded = {
        "title": "Annual report",
        "author": "Ada Lovelace",
        "created": "2026-03-14T23:30:00Z",
        "modified": "2026-04-01T08:00:00Z",
        "last_modified_by": "Bob",
    }
    assert as_tuples(deduce_from_embedded(embedded)) == [
        ("title", "Annual report", "embedded"),
        ("author", "Ada Lovelace", "embedded"),
        ("date", "2026-03-14", "embedded"),
    ]


def test_the_modification_date_and_the_last_editor_are_not_deduced() -> None:
    got = deduce_from_embedded(
        {
            "title": None,
            "author": None,
            "modified": "2026-04-01T08:00:00Z",
            "last_modified_by": "Bob",
        }
    )
    assert got == []


@pytest.mark.parametrize(
    "value",
    [
        "User",
        "user",
        "  USER  ",
        "Utilisateur",
        "Benutzer",
        "admin",
        "Administrator",
        "Administrateur",
        "Owner",
        "Microsoft Office User",
        "Microsoft  Office  User",
        "Document1",
        "document12",
        "Dokument1",
        "PowerPoint Presentation",
        "Présentation PowerPoint",
        "PowerPoint-Präsentation",
        "Untitled",
        "Untitled 2",
        "Unbenannt",
        "Sans titre",
        "Sans titre 1",
        "Titre du document",
        "Microsoft Word - budget.doc",
        "microsoft word - Budget 2026.docx",
        "Microsoft Excel - sheet.xls",
        "",
        "   ",
    ],
)
def test_office_defaults_are_placeholders(value: str) -> None:
    assert is_placeholder(value)


@pytest.mark.parametrize(
    "value",
    [
        "Ada Lovelace",
        "Administrator Guide",
        "Document management policy",
        "User manual",
        "Owner's agreement",
        "Untitled masterpiece",
        "Microsoft Word",
        "Rapport 2026",
    ],
)
def test_real_values_are_not_placeholders(value: str) -> None:
    assert not is_placeholder(value)


def test_a_placeholder_gives_no_field_but_the_other_fields_stay() -> None:
    got = deduce_from_embedded(
        {"title": "Document1", "author": "User", "created": "2019-01-15T09:00:00Z"}
    )
    assert as_tuples(got) == [("date", "2019-01-15", "embedded")]


@pytest.mark.parametrize(
    "created", [None, "", "2026", "2026-13-01T00:00:00Z", "not a date", 20260314]
)
def test_no_date_is_deduced_from_a_creation_time_that_is_not_one(created: object) -> None:
    got = deduce_from_embedded({"title": "T", "created": created})
    assert [d.name for d in got] == ["title"]


def test_embedded_values_that_are_not_text_are_ignored() -> None:
    assert deduce_from_embedded({"title": 12, "author": ["Ada"], "created": None}) == []


# -- the level -------------------------------------------------------------------------------------


def test_a_document_is_level_one_only_when_both_stamps_carry_the_current_producer() -> None:
    both = PREQUAL_PRODUCER
    assert level(doc_producer=both, content_producer=both) == "L1"
    assert level(doc_producer=both, content_producer=None) == "L0"
    assert level(doc_producer=None, content_producer=both) == "L0"
    assert level(doc_producer=None, content_producer=None) == "L0"
    assert level(doc_producer="tct-prequal@0", content_producer=both) == "L0"
    assert level(doc_producer=both, content_producer="tct-prequal@2") == "L0"
