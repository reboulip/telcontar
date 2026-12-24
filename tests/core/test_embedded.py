"""The embedded-metadata readers: Office core properties, PDF info, e-mail headers, hostile input."""

from __future__ import annotations

import io
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from benchmarks.corpusgen.cache import ensure_corpus, load_ground_truth
from telcontar.core.extraction import embedded
from telcontar.core.extraction.embedded import (
    KEYS,
    MAX_TEXT_CHARS,
    clean_text,
    parse_pdf_date,
    parse_w3cdtf,
    read_embedded,
)
from tests.support.prequal import (
    core_xml,
    eml_bytes,
    ooxml_bytes,
    pdf_bytes,
    stream_of,
)

REPO = Path(__file__).resolve().parents[2]


def read(data: bytes, name: str = "file") -> dict[str, str | None] | None:
    return read_embedded(stream_of(data), name)


FULL = {
    "title": "Annual report",
    "author": "Ada Lovelace",
    "last_modified_by": "Bob Babbage",
    "created": "2026-03-14T09:30:00Z",
    "modified": "2026-04-01T08:00:00Z",
}


# -- Office Open XML -------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["docx", "xlsx", "pptx"])
def test_office_core_properties_are_read(kind: str) -> None:
    assert read(ooxml_bytes(kind, **FULL), f"x.{kind}") == FULL


def test_the_result_has_the_five_keys_in_the_stored_order() -> None:
    facts = read(ooxml_bytes("docx", title="Only a title"))
    assert facts is not None and tuple(facts) == KEYS
    assert facts == {
        "title": "Only a title",
        "author": None,
        "created": None,
        "modified": None,
        "last_modified_by": None,
    }


def test_the_format_comes_from_the_bytes_not_from_the_extension() -> None:
    data = ooxml_bytes("docx", title="Hidden in a .bin")
    for name in ("file.bin", "file.txt", "file", "file.pdf", "file.eml"):
        assert read(data, name) is not None and read(data, name)["title"] == "Hidden in a .bin"
    assert read(b"not an office file at all", "file.docx") is None


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("2026-03-14T09:30:00Z", "2026-03-14T09:30:00Z"),
        ("2026-03-14T09:30:00", "2026-03-14T09:30:00Z"),  # no Z: UTC
        ("2026-03-14T09:30", "2026-03-14T09:30:00Z"),
        ("2026-03-14T09:30:00.250Z", "2026-03-14T09:30:00Z"),
        ("2026-03-14T09:30:00+01:00", "2026-03-14T08:30:00Z"),
        ("2026-03-14T09:30:00-0530", "2026-03-14T15:00:00Z"),
        ("2026-03-14T00:30:00+02", "2026-03-13T22:30:00Z"),
        ("2026-03-14", "2026-03-14T00:00:00Z"),
        ("2026-03", "2026-03-01T00:00:00Z"),
        ("  2026-03-14T09:30:00Z  ", "2026-03-14T09:30:00Z"),
    ],
)
def test_office_dates_are_normalised_to_utc(written: str, expected: str) -> None:
    assert parse_w3cdtf(written) == expected
    assert read(ooxml_bytes("docx", created=written))["created"] == expected  # type: ignore[index]


@pytest.mark.parametrize(
    "written",
    ["", "yesterday", "2026-13-01T00:00:00Z", "2026-03-32", "1850-01-01T00:00:00Z", "26-03-14"],
)
def test_a_date_that_does_not_parse_is_dropped_not_guessed(written: str) -> None:
    assert parse_w3cdtf(written) is None
    facts = read(ooxml_bytes("docx", title="T", created=written))
    assert facts is not None and facts["created"] is None and facts["title"] == "T"


def test_placeholders_are_not_judged_by_the_reader() -> None:
    facts = read(ooxml_bytes("docx", title="Document1", author="User"))
    assert facts is not None and (facts["title"], facts["author"]) == ("Document1", "User")


def test_a_zip_that_is_not_an_office_file_gives_nothing() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        archive.writestr("meta.xml", "<meta/>")
    assert read(buffer.getvalue(), "letter.odt") is None
    assert read(ooxml_bytes("docx"), "x.docx") is None  # an Office file with no core part


def test_core_properties_with_no_value_give_nothing() -> None:
    assert read(ooxml_bytes("docx", core=core_xml())) is None
    assert read(ooxml_bytes("docx", core=core_xml(title="   ", author=""))) is None


def test_the_first_value_of_a_property_wins_and_unknown_elements_are_ignored() -> None:
    core = (
        b'<cp:coreProperties xmlns:cp="c" xmlns:dc="d">'
        b"<dc:subject>ignored</dc:subject><dc:title>first</dc:title><dc:title>second</dc:title>"
        b"<dc:creator>Ada</dc:creator></cp:coreProperties>"
    )
    facts = read(ooxml_bytes("docx", core=core))
    assert facts is not None and (facts["title"], facts["author"]) == ("first", "Ada")


def test_text_values_are_one_clean_line() -> None:
    core = core_xml(title="Line one\n  line\ttwo", author="  Ada \r\n Lovelace ")
    facts = read(ooxml_bytes("docx", core=core))
    assert facts is not None
    assert (facts["title"], facts["author"]) == ("Line one line two", "Ada Lovelace")
    long = read(ooxml_bytes("docx", title="x" * 5000))
    assert long is not None and len(long["title"] or "") == MAX_TEXT_CHARS


def test_a_control_character_that_xml_forbids_makes_the_part_unreadable() -> None:
    core = core_xml(title="bell" + chr(7))  # not well-formed XML 1.0
    assert read(ooxml_bytes("docx", core=core)) is None


def test_clean_text_drops_what_json_records_cannot_hold() -> None:
    lone_surrogate = chr(0xD800)
    private_use = chr(0xE000)
    nbsp = chr(0xA0)
    assert clean_text(f"a{lone_surrogate}b{private_use}c") == "abc"
    assert clean_text(f"  a{nbsp}b \n c ") == "a b c"
    assert clean_text(chr(7) + chr(27)) is None
    assert clean_text("") is None and clean_text(None) is None and clean_text(12) is None
    assert clean_text("é ü ß 日本語") == "é ü ß 日本語"
    assert (clean_text("a" * 600) or "") == "a" * MAX_TEXT_CHARS


def test_an_oversized_core_part_is_refused_before_it_is_read() -> None:
    big = core_xml(title="T" + " " * (embedded.MAX_OOXML_MEMBER + 10))
    data = ooxml_bytes("docx", core=big)
    assert len(data) < embedded.MAX_OOXML_MEMBER  # the zip is small, the part declares a big size
    assert read(data) is None


def test_a_part_that_lies_about_its_size_gives_nothing() -> None:
    data = ooxml_bytes("docx", core=core_xml(title="T" + " " * (embedded.MAX_OOXML_MEMBER + 10)))
    patched = bytearray(data)
    last_entry = patched.rfind(b"PK\x01\x02")  # the central-directory entry of docProps/core.xml
    patched[last_entry + 24 : last_entry + 28] = (10).to_bytes(4, "little")  # "10 bytes"
    assert read(bytes(patched)) is None  # the decompressor notices the size and CRC mismatch


@pytest.mark.parametrize(
    "core",
    [
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><cp:coreProperties '
        b'xmlns:cp="c" xmlns:dc="d"><dc:title>&a;</dc:title></cp:coreProperties>',
        b'<!DOCTYPE cp:coreProperties SYSTEM "http://example.invalid/x.dtd"><cp:coreProperties '
        b'xmlns:cp="c" xmlns:dc="d"><dc:title>T</dc:title></cp:coreProperties>',
        b"<cp:coreProperties",  # not well formed
        b"not xml",
        b"",
    ],
)
def test_a_core_part_with_a_dtd_or_broken_xml_gives_nothing(core: bytes) -> None:
    assert read(ooxml_bytes("docx", core=core)) is None


def test_a_truncated_or_corrupt_zip_gives_nothing() -> None:
    data = ooxml_bytes("docx", **FULL)
    assert read(data[: len(data) // 2]) is None
    assert read(data[:30]) is None
    assert read(b"PK\x03\x04" + b"\x00" * 100) is None
    assert read(b"PK\x03\x04") is None


# -- PDF -------------------------------------------------------------------------------------------


def test_pdf_info_is_read() -> None:
    data = pdf_bytes(
        {
            "Title": "Annual report",
            "Author": "Ada Lovelace",
            "CreationDate": "D:20260314093000Z",
            "ModDate": "D:20260401080000Z",
        }
    )
    assert read(data, "r.pdf") == {
        "title": "Annual report",
        "author": "Ada Lovelace",
        "created": "2026-03-14T09:30:00Z",
        "modified": "2026-04-01T08:00:00Z",
        "last_modified_by": None,
    }


def test_pdf_strings_may_be_utf16_and_values_may_be_indirect_objects() -> None:
    info = {"Title": "Café, naïveté - 日本語", "Author": "Zoë (Ünal)", "CreationDate": "D:2026"}
    for indirect in (False, True):
        facts = read(pdf_bytes(info, indirect=indirect))
        assert facts is not None
        assert facts["title"] == "Café, naïveté - 日本語" and facts["author"] == "Zoë (Ünal)"
        assert facts["created"] == "2026-01-01T00:00:00Z"


def test_the_pdf_header_may_follow_a_little_junk() -> None:
    facts = read(pdf_bytes({"Title": "Junk first"}, junk_before=b"\x00junk\n" * 20))
    assert facts is not None and facts["title"] == "Junk first"


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("D:20260314093000Z", "2026-03-14T09:30:00Z"),
        ("D:20260314093000+01'00'", "2026-03-14T08:30:00Z"),
        ("D:20260314093000+01'00", "2026-03-14T08:30:00Z"),
        ("D:20260314093000-0530", "2026-03-14T15:00:00Z"),
        ("D:20260314093000+01", "2026-03-14T08:30:00Z"),
        ("D:20260314093000", "2026-03-14T09:30:00Z"),  # no zone: UTC
        ("D:202603140930", "2026-03-14T09:30:00Z"),
        ("D:20260314", "2026-03-14T00:00:00Z"),
        ("D:202603", "2026-03-01T00:00:00Z"),
        ("D:2026", "2026-01-01T00:00:00Z"),
        ("20260314093000Z", "2026-03-14T09:30:00Z"),  # the D: prefix is missing
        ("D:20260314000000+02'00'", "2026-03-13T22:00:00Z"),
    ],
)
def test_pdf_dates_are_normalised_to_utc(written: str, expected: str) -> None:
    assert parse_pdf_date(written) == expected


@pytest.mark.parametrize("written", ["", "D:", "D:abcd", "D:20261301", "D:20260230", "yesterday"])
def test_a_pdf_date_that_does_not_parse_is_dropped(written: str) -> None:
    assert parse_pdf_date(written) is None


def test_a_pdf_without_info_or_with_an_empty_one_gives_nothing() -> None:
    assert read(pdf_bytes(None), "x.pdf") is None
    assert read(pdf_bytes({}), "x.pdf") is None
    assert read(pdf_bytes({"Title": ""}), "x.pdf") is None


def test_an_encrypted_pdf_gives_nothing() -> None:
    encrypt = (
        b"/Encrypt << /Filter /Standard /V 1 /R 2 /P -4 "
        b"/O (aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa) /U (bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb) >> "
        b"/ID [(abcdefghijklmnop) (abcdefghijklmnop)]"
    )
    assert read(pdf_bytes({"Title": "Secret"}, extra_trailer=encrypt), "x.pdf") is None


def test_a_corrupt_or_truncated_pdf_gives_nothing() -> None:
    data = pdf_bytes({"Title": "T", "Author": "A"})
    assert read(data[: len(data) // 2], "x.pdf") is None
    assert read(b"%PDF-1.4\nthis is not a pdf\n", "x.pdf") is None
    assert read(b"%PDF-", "x.pdf") is None
    assert read(b"%PDF-1.7\n" + bytes(range(256)) * 40, "x.pdf") is None


def test_a_pdf_over_the_size_cap_is_not_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    data = pdf_bytes({"Title": "Too big"})
    assert read(data) is not None
    monkeypatch.setattr(embedded, "MAX_PDF_BYTES", len(data) - 1)
    assert read(data) is None


def test_a_pdf_is_parsed_in_another_process() -> None:
    code = (
        "import io, sys\n"
        "from telcontar.core.extraction import process\n"
        "from telcontar.core.extraction.embedded import read_embedded\n"
        "assert read_embedded(io.BytesIO(b'plain text'), 'a.txt') is None\n"
        "assert not process._idle, 'started too early'\n"
        "read_embedded(io.BytesIO(b'%PDF-1.4'), 'a.pdf')\n"
        "assert process._idle and 'pypdfium2' not in sys.modules\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr


# -- e-mail ----------------------------------------------------------------------------------------


def test_mail_headers_give_title_author_and_creation_time() -> None:
    data = eml_bytes(
        subject="Quarterly figures",
        sender="Ada Lovelace <ada@example.org>",
        date="Sat, 14 Mar 2026 09:30:00 +0100",
    )
    assert read(data, "m.eml") == {
        "title": "Quarterly figures",
        "author": "Ada Lovelace",
        "created": "2026-03-14T08:30:00Z",
        "modified": None,
        "last_modified_by": None,
    }


def test_a_mail_is_recognised_by_its_extension_and_its_headers_only() -> None:
    data = eml_bytes(subject="Hello", sender="a@b.org", date="Sat, 14 Mar 2026 09:30:00 +0000")
    assert read(data, "m.txt") is None and read(data, "") is None
    assert read(data, "M.EML") is not None
    assert read(b"Just some text\nwith lines\n", "m.eml") is None
    assert read(b"", "m.eml") is None
    assert read(bytes(range(256)) * 4, "m.eml") is None


def test_mail_headers_are_decoded_and_the_address_is_the_fallback_author() -> None:
    encoded = eml_bytes(subject="=?utf-8?q?Caf=C3=A9_du_matin?=", sender="a.b@example.org")
    assert read(encoded, "m.eml") == {
        "title": "Café du matin",
        "author": "a.b@example.org",
        "created": None,
        "modified": None,
        "last_modified_by": None,
    }
    quoted = read(eml_bytes(sender='"Zoë Ünal" <zoe@example.org>', subject="s"), "m.eml")
    assert quoted is not None and quoted["author"] == "Zoë Ünal"


def test_one_mail_header_is_enough_and_a_bad_date_is_dropped() -> None:
    only_date = read(eml_bytes(date="Sat, 14 Mar 2026 09:30:00 -0000"), "m.eml")
    assert only_date is not None and only_date["created"] == "2026-03-14T09:30:00Z"
    bad = read(eml_bytes(subject="s", date="the day before yesterday"), "m.eml")
    assert bad is not None and bad["created"] is None and bad["title"] == "s"
    assert read(eml_bytes(extra={"X-Other": "1"}), "m.eml") is None  # no header we know


def test_header_bytes_that_are_not_utf8_never_become_lone_surrogates() -> None:
    data = b"From: Jos\xe9 <jose@example.org>\r\nSubject: caf\xe9\r\n\r\nbody"
    facts = read(data, "m.eml")
    assert facts is not None and facts["title"] is not None
    for value in facts.values():
        if value is not None:
            value.encode("utf-8")  # a lone surrogate would raise: JSON records could not hold it


def test_the_body_of_a_mail_is_not_read_past_the_header_cap() -> None:
    data = eml_bytes(
        subject="Big", sender="a@b.org", body="x" * (embedded.MAX_EML_HEADER_BYTES * 4)
    )
    facts = read(data, "m.eml")
    assert facts is not None and facts["title"] == "Big"


# -- the reader never raises ---------------------------------------------------------------------


class _Broken(io.BytesIO):
    def seek(self, *args: object, **kwargs: object) -> int:  # type: ignore[override]
        raise OSError("not seekable")


def test_a_stream_that_fails_gives_nothing() -> None:
    assert read_embedded(_Broken(b"%PDF-1.4"), "x.pdf") is None


@pytest.mark.parametrize("seed", range(8))
def test_random_bytes_behind_every_magic_number_give_nothing(seed: int) -> None:
    import random

    noise = random.Random(seed).randbytes(2048)
    for prefix in (b"PK\x03\x04", b"%PDF-1.4\n", b""):
        assert read(prefix + noise, "x.eml") is None


# -- against the generated corpora ----------------------------------------------------------------


@pytest.mark.parametrize("corpus", ["household", "sirh", "labo"])
def test_the_readers_agree_with_the_ground_truth_of_the_synthetic_corpora(corpus: str) -> None:
    """Every Office and PDF file of the S corpora gives exactly the embedded metadata the
    generator recorded (including the deliberately wrong values), and every mail gives its own
    subject and date."""
    root = ensure_corpus(corpus, "S")
    truth = load_ground_truth(root)
    checked = mails = 0
    for entry in truth["documents"]:
        path = root / "tree" / entry["path"]
        with path.open("rb") as stream:
            found = read_embedded(stream, path.name)
        if entry.get("embedded_metadata") is not None:
            assert found == entry["embedded_metadata"], entry["path"]
            checked += 1
        elif entry["format"] == "eml":
            assert found is not None, entry["path"]
            assert found["created"] is not None and found["created"][:10] == entry["date"]
            assert found["title"] == entry["title"]
            mails += 1
        else:
            assert found is None, entry["path"]
    assert checked > 0 and mails > 0
