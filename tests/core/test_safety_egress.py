"""The egress decision of ``doc.text``: local-only, allowlist, labels, personal data, the log."""

from __future__ import annotations

import io
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.context import EMBEDDED_ACTORS
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.extraction.embedded import read_labels
from telcontar.core.extraction.text import _cache_path
from telcontar.core.home import TctHome
from telcontar.core.repository.kbtoml import read_kb_toml, update_kb_toml
from telcontar.core.safety import UNTRUSTED_BEGIN, UNTRUSTED_END, pii
from telcontar.core.userconfig import UserConfig, update_user_config
from tests.core.test_extraction_docx import STYLES, W, paragraph
from tests.support.prequal import ooxml_bytes
from tests.support.scan import base_of, open_client, put, scan_result, start

EMAIL = "marie.durand@example.org"
IBAN = "FR14 2004 1010 0505 0001 3M02 606"
PHONE = "01 99 00 12 34"
BODY = f"Contact {EMAIL}, phone {PHONE}, pay to {IBAN}. " + "filler " * 40


def custom_xml(label: str | None) -> bytes:
    name = 'name="MSIP_Label_11111111-0000-4000-8000-000000000003_Name"'
    prop = f'<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="2" {name}>'
    value = f"<vt:lpwstr>{label}</vt:lpwstr></property>" if label else ""
    return (
        '<?xml version="1.0"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/'
        '2006/custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/'
        f'docPropsVTypes">{prop}{value if label else ""}</Properties>'
    ).encode()


def docx(label: str | bytes | None) -> bytes:
    document = (
        f'<?xml version="1.0"?><w:document {W}><w:body>{paragraph("Plan", "Heading1")}'
        f"{paragraph('word ' * 40)}</w:body></w:document>"
    ).encode()
    members = {"word/document.xml": document, "word/styles.xml": STYLES}
    if isinstance(label, bytes):
        members["docProps/custom.xml"] = label
    elif label:
        members["docProps/custom.xml"] = custom_xml(label)
    return ooxml_bytes("docx", members=members)


async def build(tct_home: Path, tmp_path: Path, config: dict[str, Any] | None = None) -> Any:
    if config:
        update_user_config(TctHome(tct_home), config)
    cm = open_client(tct_home)
    client: InProcessClient = await cm.__aenter__()
    base = tmp_path / "base"
    put(base, "notes/contact.txt", BODY)
    put(base, "other/plain.txt", "nothing here " * 20)
    for name, label in {
        "label.docx": "Confidential",
        "open.docx": None,
        "broken.docx": b"<not xml",
    }.items():
        target = base / "notes" / name
        target.write_bytes(docx(label))
    kb = await start(client, base)
    await scan_result(client, kb)
    return cm, client, kb


@pytest.fixture
async def env(tct_home: Path, tmp_path: Path) -> AsyncIterator[Any]:
    cm, client, kb = await build(tct_home, tmp_path)
    yield client, kb
    await cm.__aexit__(None, None, None)


def rows(client: InProcessClient, kb: str) -> list[dict[str, Any]]:
    return [dict(r) for r in base_of(client, kb).state.query("SELECT * FROM egress ORDER BY id")]


async def read(client: InProcessClient, kb: str, path: str, actor: str = "mcp:test") -> Any:
    return await client.engine.call("doc.text", {"kb": kb, "doc": path}, actor=actor)


async def refused(client: InProcessClient, kb: str, path: str, actor: str = "mcp:test") -> TctError:
    with pytest.raises(TctError) as caught:
        await read(client, kb, path, actor)
    assert caught.value.code == ErrorCode.egress_blocked
    return caught.value


def configure(client: InProcessClient, **sections: Any) -> None:
    client.engine.config = UserConfig.model_validate(sections)


# -- the default: log and wrap, refuse nothing -----------------------------------------------------


async def test_by_default_a_runtime_gets_wrapped_text_and_one_row_per_fragment(env: Any) -> None:
    client, kb = env
    result = await read(client, kb, "notes/contact.txt")
    (fragment,) = result["fragments"]
    assert fragment["text"].startswith(UNTRUSTED_BEGIN) and fragment["text"].endswith(UNTRUSTED_END)
    assert EMAIL in fragment["text"]
    (row,) = rows(client, kb)
    assert row["fragment_id"] == fragment["fragment_id"] and row["decision"] == "allowed"
    assert row["reason"] is None and row["destination"] == "runtime_llm"
    assert row["chars"] == fragment["chars"]


async def test_the_embedded_runtime_is_logged_as_its_own_destination(env: Any) -> None:
    client, kb = env
    for actor in sorted(EMBEDDED_ACTORS):
        await read(client, kb, "other/plain.txt", actor)
    assert {(r["actor"], r["destination"]) for r in rows(client, kb)} == {
        (actor, "embedded_runtime") for actor in EMBEDDED_ACTORS
    }


async def test_a_local_actor_gets_the_raw_text_and_no_row(env: Any) -> None:
    client, kb = env
    configure(
        client, egress={"mode": "local_only"}, sensitivity={"enabled": True, "default": "block"}
    )
    result = await client.call("doc.text", {"kb": kb, "doc": "notes/contact.txt"})
    assert result["fragments"][0]["text"].startswith("Contact")
    assert rows(client, kb) == []


# -- local-only and the allowlist ------------------------------------------------------------------


async def test_local_only_refuses_a_runtime_and_logs_the_refusal(env: Any) -> None:
    client, kb = env
    configure(client, egress={"mode": "local_only"})
    error = await refused(client, kb, "notes/contact.txt")
    assert error.data == {"reason": "local_only"}
    (row,) = rows(client, kb)
    assert row["decision"] == "blocked" and row["reason"] == "local_only" and row["chars"] == 0


async def test_a_runtime_declared_local_is_served_and_logged_as_local(env: Any) -> None:
    client, kb = env
    configure(client, egress={"mode": "local_only", "local_runtimes": ["mcp:ollama"]})
    await read(client, kb, "notes/contact.txt", actor="mcp:ollama")
    (row,) = rows(client, kb)
    assert row["destination"] == "local_runtime" and row["decision"] == "allowed"
    await refused(client, kb, "notes/contact.txt", actor="mcp:other")


async def test_the_base_can_ask_for_local_only_but_never_for_less(env: Any) -> None:
    client, kb = env
    handle = base_of(client, kb)
    handle.settings = replace(handle.settings, egress_mode="local_only")
    await refused(client, kb, "notes/contact.txt")
    configure(client, egress={"mode": "allowed"})
    await refused(client, kb, "notes/contact.txt")  # the user setting does not loosen the base


async def test_the_allowlist_keeps_other_folders_in_the_base(env: Any) -> None:
    client, kb = env
    handle = base_of(client, kb)
    handle.settings = replace(handle.settings, allowlist_dirs=("notes",))
    await read(client, kb, "notes/contact.txt")
    error = await refused(client, kb, "other/plain.txt")
    assert error.data == {"reason": "allowlist"}


# -- personal data ---------------------------------------------------------------------------------


async def test_a_mask_rule_replaces_each_class_and_logs_the_mask(env: Any) -> None:
    client, kb = env
    configure(
        client,
        sensitivity={"enabled": True, "pii": {"email": "mask", "phone": "mask", "iban": "mask"}},
    )
    result = await read(client, kb, "notes/contact.txt")
    text = result["fragments"][0]["text"]
    assert "[EMAIL]" in text and "[PHONE]" in text and "[IBAN]" in text
    assert EMAIL not in text and PHONE not in text and "2004 1010" not in text
    (row,) = rows(client, kb)
    assert row["decision"] == "masked" and row["reason"] == "pii:email,iban,phone"
    assert row["chars"] == len(text) - len(UNTRUSTED_BEGIN) - len(UNTRUSTED_END) - 2


async def test_a_block_rule_refuses_and_a_text_without_that_class_passes(env: Any) -> None:
    client, kb = env
    configure(client, sensitivity={"enabled": True, "pii": {"email": "block"}})
    assert (await refused(client, kb, "notes/contact.txt")).data == {"reason": "pii:email"}
    await read(client, kb, "other/plain.txt")


async def test_a_refusal_is_not_stored_so_a_policy_change_applies_at_once(env: Any) -> None:
    client, kb = env
    configure(client, sensitivity={"enabled": True, "default": "block"})
    await refused(client, kb, "notes/contact.txt")
    configure(client, sensitivity={"enabled": False})
    await read(client, kb, "notes/contact.txt")


async def test_person_rules_fail_closed_without_spans_and_mask_with_them(env: Any) -> None:
    client, kb = env
    configure(client, sensitivity={"enabled": True, "pii": {"person": "mask"}})
    local = await client.call("doc.text", {"kb": kb, "doc": "notes/contact.txt"})
    assert (await refused(client, kb, "notes/contact.txt")).data == {"reason": "pii_unchecked"}
    sidecar = _cache_path(base_of(client, kb), local["content_id"]).with_suffix(".pii.json")
    start_at = BODY.index("Contact") + len("Contact ")
    sidecar.write_text(
        json.dumps({"producer": "test", "spans": [[start_at, start_at + 5, "person", 0.9]]})
    )
    result = await read(client, kb, "notes/contact.txt")
    assert "[PERSON]" in result["fragments"][0]["text"]
    assert "marie" not in result["fragments"][0]["text"][: len(UNTRUSTED_BEGIN) + 20]


# -- labels ----------------------------------------------------------------------------------------


async def test_a_label_rule_blocks_that_label_only(env: Any) -> None:
    client, kb = env
    configure(client, sensitivity={"enabled": True, "labels": {"confidential": "block"}})
    assert (await refused(client, kb, "notes/label.docx")).data == {"reason": "label:Confidential"}
    await read(client, kb, "notes/open.docx")


async def test_a_label_that_cannot_be_read_is_refused_when_a_rule_acts(env: Any) -> None:
    client, kb = env
    configure(client, sensitivity={"enabled": True, "labels": {"secret": "block"}})
    assert (await refused(client, kb, "notes/broken.docx")).data == {"reason": "label_unreadable"}
    configure(client, sensitivity={"enabled": False})
    await read(client, kb, "notes/broken.docx")


async def test_a_label_mask_rule_masks_every_class_so_it_needs_person_spans(env: Any) -> None:
    client, kb = env
    configure(client, sensitivity={"enabled": True, "labels": {"confidential": "mask"}})
    local = await client.call("doc.text", {"kb": kb, "doc": "notes/label.docx"})
    assert (await refused(client, kb, "notes/label.docx")).data == {"reason": "pii_unchecked"}
    sidecar = _cache_path(base_of(client, kb), local["content_id"]).with_suffix(".pii.json")
    sidecar.write_text(json.dumps({"producer": "test", "spans": []}))
    await read(client, kb, "notes/label.docx")
    assert rows(client, kb)[-1]["reason"] == "label:Confidential"


# -- the pattern detectors -------------------------------------------------------------------------


def test_the_detectors_find_what_has_the_shape_and_check_the_ibans() -> None:
    text = f"{EMAIL} {IBAN} {PHONE} and FR00 2004 1010 0505 0001 3M02 606 and 12 34"
    found = [(s.cls, text[s.start : s.end]) for s in pii.find(text)]
    assert found == [("email", EMAIL), ("iban", IBAN), ("phone", PHONE)]  # bad key, short digits


def test_international_phones_and_masking_keep_the_rest_of_the_text() -> None:
    text = "call +33 1 99 00 12 34 now"
    spans = pii.find(text)
    assert [s.cls for s in spans] == ["phone"]
    assert pii.mask(text, spans) == "call [PHONE] now"


def test_overlapping_spans_keep_the_first_and_the_longer() -> None:
    spans = [pii.Span("phone", 0, 5), pii.Span("iban", 0, 9), pii.Span("email", 6, 12)]
    assert [(s.cls, s.start, s.end) for s in pii.disjoint(spans)] == [("iban", 0, 9)]


def test_a_missing_or_broken_sidecar_is_none(tmp_path: Path) -> None:
    assert pii.load_person_spans(tmp_path / "none.json") is None
    (tmp_path / "bad.json").write_text("{")
    assert pii.load_person_spans(tmp_path / "bad.json") is None
    (tmp_path / "ok.json").write_text('{"spans": [[1, 4, "person", 0.5]]}')
    assert pii.load_person_spans(tmp_path / "ok.json") == [pii.Span("person", 1, 4)]


# -- the label reader and the settings -------------------------------------------------------------


def test_read_labels_reads_the_name_and_says_none_without_a_label() -> None:
    assert read_labels(io.BytesIO(docx("Internal"))) == "Internal"
    assert read_labels(io.BytesIO(docx(None))) is None
    assert read_labels(io.BytesIO(b"plain text")) is None


def test_read_labels_raises_for_an_unreadable_office_file() -> None:
    with pytest.raises(Exception):  # noqa: B017 - any error means "unreadable"
        read_labels(io.BytesIO(docx(b"<not xml")))
    with pytest.raises(ValueError):
        read_labels(io.BytesIO(docx(b"<!DOCTYPE x><Properties/>")))


def test_everything_is_off_by_default() -> None:
    config = UserConfig()
    assert config.egress.mode == "allowed" and config.egress.local_runtimes == []
    assert config.sensitivity.enabled is False and config.sensitivity.default == "allow"


async def test_kb_toml_egress_table_is_read(env: Any) -> None:
    client, kb = env
    handle = base_of(client, kb)
    path = handle.root / ".tct" / "kb.toml"
    update_kb_toml(path, {"egress": {"mode": "local_only", "allowlist_dirs": ["notes", "a/b"]}})
    settings = read_kb_toml(path)
    assert settings.egress_mode == "local_only" and settings.allowlist_dirs == ("notes", "a/b")
    assert read_kb_toml(path).approval_mode is None
