"""Convert a 1.x TOML profile into the 2.x Markdown format (``tct profile convert``).

Pure: it reads the file and returns text, so no base, no state and no daemon are involved. It
never imports the 1.x code (``server.profile``); the three 1.x profiles are tested through
copies under ``tests/fixtures/profiles-1x/``.

Mapping: ``name`` -> ``id``; ``document_types`` as is (labels stay plain strings: the language
of a custom file is unknown); ``entities.role_taxonomy`` -> ``roles``; ``entities.salient_cap``
-> ``salient_actor_cap``; ``extraction.required`` -> ``required, importance 3``;
``extraction.optional`` -> ``importance 2``; ``type`` is added as required (1.x always required
it); the 1.x field ``provenance`` ("why the document is here") is renamed ``purpose`` so that it
does not clash with per-field provenance; ``synthesis.title`` + ``sections`` ->
``synthesis_template`` (a Markdown skeleton); ``synthesis.instructions`` and ``naming.instructions``
-> body sections. Dropped: ``entities.kinds`` (fixed in 2.x), ``sinks``, ``naming.convention``,
``synthesis.template`` (1.x output plumbing).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.profiles.loader import dump_document
from telcontar.core.profiles.model import ProfileDoc
from telcontar.core.tomlfile import read_toml

RENAMED_FIELDS = {"provenance": "purpose"}


def convert_toml(path: Path) -> str:
    """The Markdown profile made from a 1.x TOML file. Raise ``invalid_argument`` if it is not a
    usable 1.x profile (no name, no document type, duplicate type ids)."""
    data = read_toml(path, error_code=ErrorCode.invalid_argument)
    name = data.get("name")
    types = data.get("document_types")
    if not isinstance(name, str) or not name:
        raise _bad(path, "a 1.x profile has a `name`")
    if not isinstance(types, list) or not types:
        raise _bad(path, "a 1.x profile has at least one [[document_types]] entry")
    ids = [item.get("id") for item in types if isinstance(item, dict)]
    if len(ids) != len(types) or not all(isinstance(i, str) and i for i in ids):
        raise _bad(path, "every [[document_types]] entry has an `id`")
    if len(set(ids)) != len(ids):
        raise _bad(path, "document type ids must be unique")

    entities = data.get("entities") or {}
    extraction = data.get("extraction") or {}
    synthesis = data.get("synthesis") or {}
    fields: dict[str, Any] = {}
    for field in extraction.get("required", []):
        fields[RENAMED_FIELDS.get(field, field)] = {"required": True, "importance": 3}
    fields.setdefault("type", {"required": True, "importance": 3})
    for field in extraction.get("optional", []):
        fields.setdefault(RENAMED_FIELDS.get(field, field), {"importance": 2})

    header: dict[str, Any] = {
        "schema": 1,
        "id": name,
        "version": 1,
        "document_types": [
            {key: item[key] for key in ("id", "label", "description") if key in item}
            for item in types
        ],
    }
    if data.get("description"):
        header["description"] = data["description"]
    if entities.get("role_taxonomy"):
        header["roles"] = list(entities["role_taxonomy"])
    if entities.get("salient_cap"):
        header["salient_actor_cap"] = entities["salient_cap"]
    header["fields"] = fields
    sections = synthesis.get("sections") or []
    if synthesis.get("title") or sections:
        skeleton = [f"# {synthesis['title']}"] if synthesis.get("title") else []
        skeleton += [f"## {section}" for section in sections]
        header["synthesis_template"] = "\n\n".join(skeleton)

    body = []
    for title, text in (
        ("Synthesis", synthesis.get("instructions")),
        ("Naming", (data.get("naming") or {}).get("instructions")),
    ):
        if text:
            body.append(f"## {title}\n\n{str(text).strip()}")
    try:
        doc = ProfileDoc.model_validate(header)
    except ValueError as exc:  # a 1.x name that is not a 2.x id, for example
        raise _bad(path, f"the converted profile is not valid: {exc}") from exc
    return dump_document(doc, "\n\n".join(body))


def _bad(path: Path, message: str) -> TctError:
    return TctError(
        ErrorCode.invalid_argument,
        f"{path.name} cannot be converted: {message}",
        "Check that the file is a telcontar 1.x profile (profiles/*.toml).",
    )
