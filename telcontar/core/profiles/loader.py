"""Read, validate, merge (``extends``) and write profile files (``specs/profiles.md``).

A profile is ``---`` + a YAML header + ``---`` + a Markdown body. Every problem with a document
raises ``TctError(profile_validation)`` whose ``data["errors"]`` lists ``{pointer, message}`` (an
RFC 6901 JSON pointer into the header; at most 50). A profile file can come from a colleague, so:
the file is capped at 1 MiB and YAML anchors and aliases are refused (no alias bomb).

Inheritance merges the raw dictionaries, never validated models with their defaults (a default
would overwrite the parent's value): scalars, the child wins; maps, key by key; lists of objects
with an ``id``, by ``id`` (parent order first, new ids after); lists of strings, the union (parent
first); bodies, the parent's then the child's. ``id``, ``version`` and ``extends`` stay the
child's own. A profile can extend a built-in one only, to a depth of 8. No way exists to remove
an inherited item.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import ValidationError

from telcontar.core import yamlfile
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.profiles.model import ProfileDoc, label_text
from telcontar.core.provenance import DEFAULT_WEIGHTS, FieldSource
from telcontar.core.repository.layout import Layout
from telcontar.core.userconfig import Language

if TYPE_CHECKING:
    from telcontar.core.repository.base import KnowledgeBase

MAX_BYTES = yamlfile.MAX_BYTES
MAX_DEPTH = 8
MAX_ERRORS = 50
LOCAL = "local"


# -- errors --------------------------------------------------------------------------------------


def _invalid(profile: str, errors: list[dict[str, Any]], hint: str = "") -> TctError:
    first = errors[0]["message"] if errors else "invalid profile"
    more = f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""
    return TctError(
        ErrorCode.profile_validation,
        f"profile {profile!r} is invalid: {first}{more}",
        hint or "Fix the listed fields; the rules are in telcontar/core/profiles/schema-v1.json.",
        {"profile": profile, "errors": errors[:MAX_ERRORS]},
    )


def _pointer(loc: tuple[int | str, ...], raw: Any) -> str:
    """The JSON pointer of a Pydantic error location, walking the raw input so that the union
    branch tags Pydantic adds to a location (``str``, ``Translations``) never reach the pointer."""
    parts: list[str] = []
    node = raw
    for segment in loc:
        if isinstance(node, dict) and segment in node:
            parts.append(str(segment))
            node = node[segment]
        elif isinstance(node, list) and isinstance(segment, int) and segment < len(node):
            parts.append(str(segment))
            node = node[segment]
    return "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


# -- parsing -------------------------------------------------------------------------------------


def split_front_matter(text: str, name: str = "profile") -> tuple[str, str]:
    """``(header, body)`` of a profile text. A BOM and CRLF line ends are accepted."""
    lines = text.removeprefix("﻿").replace("\r\n", "\n").split("\n")
    if lines[0].strip() != "---":
        raise _invalid(name, [{"pointer": "", "message": "a profile starts with a --- line"}])
    for number in range(1, len(lines)):
        if lines[number].strip() == "---":
            return "\n".join(lines[1:number]), "\n".join(lines[number + 1 :]).strip("\n")
    raise _invalid(name, [{"pointer": "", "message": "the header is not closed by a --- line"}])


def parse_document(text: str, name: str = "profile") -> tuple[ProfileDoc, str, dict[str, Any]]:
    """``(header model, body, raw header)`` of one profile text, validated on its own."""
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise _invalid(name, [{"pointer": "", "message": "the profile is larger than 1 MiB"}])
    header, body = split_front_matter(text, name)
    try:
        raw = yamlfile.load(header)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        error: dict[str, Any] = {"pointer": "", "message": str(getattr(exc, "problem", exc))}
        if mark is not None:
            error["line"], error["column"] = mark.line + 2, mark.column + 1  # +1 for the --- line
        raise _invalid(name, [error]) from exc
    return _validate(raw, name), body, raw


def _validate(raw: Any, name: str) -> ProfileDoc:
    if not isinstance(raw, dict):
        raise _invalid(name, [{"pointer": "", "message": "the header must be a YAML mapping"}])
    try:
        return ProfileDoc.model_validate(raw)
    except ValidationError as exc:
        errors = []
        for item in exc.errors(include_url=False, include_context=False, include_input=False):
            loc = tuple(item["loc"])
            message = item["msg"]
            if item["type"] == "missing":
                message = f"{loc[-1]!r} is required"
            errors.append({"pointer": _pointer(loc, raw), "message": message})
        # A union (a label is a string or a map) reports one error per branch: keep the deepest.
        errors = [
            e
            for e in errors
            if not any(o["pointer"].startswith(e["pointer"] + "/") for o in errors)
        ]
        raise _invalid(name, errors) from exc


def dump_document(doc: ProfileDoc, body: str = "") -> str:
    """The text of a profile: default values left out, so load -> dump -> load is unchanged."""
    data = doc.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    header = yamlfile.dump(data)
    text = f"---\n{header}---\n"
    body = body.strip("\n")
    return text + (f"\n{body}\n" if body else "")


# -- inheritance ---------------------------------------------------------------------------------


def _merge(parent: dict[str, Any], child: dict[str, Any]) -> dict[str, Any]:
    merged = dict(parent)
    for key, value in child.items():
        before = parent.get(key)
        if isinstance(before, dict) and isinstance(value, dict):
            merged[key] = _merge(before, value)
        elif isinstance(before, list) and isinstance(value, list):
            merged[key] = _merge_lists(before, value)
        else:
            merged[key] = value
    return merged


def _merge_lists(parent: list[Any], child: list[Any]) -> list[Any]:
    items = parent + child
    if items and all(isinstance(item, dict) and "id" in item for item in items):
        by_id: dict[Any, Any] = {item["id"]: item for item in parent}
        for item in child:
            known = by_id.get(item["id"])
            by_id[item["id"]] = _merge(known, item) if known is not None else item
        return list(by_id.values())
    return parent + [item for item in child if item not in parent]


# -- the effective profile -----------------------------------------------------------------------


@dataclass(frozen=True)
class Profile:
    """A profile with ``extends`` applied. ``lineage`` lists the ids, ancestors first."""

    doc: ProfileDoc
    body: str
    lineage: tuple[str, ...]

    @property
    def id(self) -> str:
        return self.doc.id

    @property
    def version(self) -> int:
        """Informational: a stored value is compared with ``field_version``, not with this."""
        return self.doc.version

    def label(self, lang: Language | None = None) -> str:
        return label_text(self.doc.label, lang, self.doc.id)

    def document_type_ids(self) -> tuple[str, ...]:
        return tuple(item.id for item in self.doc.document_types)

    def required_fields(self) -> tuple[str, ...]:
        """The fields a document needs to reach its level, in declaration order."""
        return tuple(name for name, field in self.doc.fields.items() if field.required)

    def importance(self, name: str) -> int:
        field = self.doc.fields.get(name)
        return field.importance if field is not None else 1

    def field_version(self, name: str) -> int | None:
        """The version of a field's definition (ADR-33), or ``None`` if the profile has no such
        field (a value stored under it is then stale)."""
        field = self.doc.fields.get(name)
        return field.version if field is not None else None

    def weights(self) -> dict[FieldSource, float]:
        """The reliability weight of each source: the defaults, overridden by the profile."""
        return {**DEFAULT_WEIGHTS, **self.doc.source_weights}


def builtin_ids() -> tuple[str, ...]:
    """The ids of the profiles shipped in the package, sorted."""
    folder = resources.files("telcontar").joinpath("profiles")
    return tuple(
        sorted(Path(item.name).stem for item in folder.iterdir() if item.name.endswith(".md"))
    )


def type_labels(kb: KnowledgeBase, lang: str | None) -> dict[str, str]:
    """The label in ``lang`` of each document type of the base's profile; empty without ``lang``."""
    if lang is None:
        return {}
    types = load_profile(kb.settings.profile, root=kb.root).doc.document_types
    return {item.id: label_text(item.label, lang, item.id) for item in types}


def load_profile(ref: str, *, root: Path | None = None) -> Profile:
    """The profile ``ref``: a built-in id, or ``"local"`` for ``<root>/.tct/profile.md``."""
    return _load(ref, root, ())


def _read(ref: str, root: Path | None) -> tuple[str, str]:
    """``(text, display name)`` of a profile source."""
    if ref == LOCAL:
        if root is None:
            raise TctError(
                ErrorCode.invalid_argument, "the 'local' profile needs the root of a base"
            )
        path = Layout(root).profile_md
        try:
            if path.stat().st_size > MAX_BYTES:
                raise _invalid(str(path), [{"pointer": "", "message": "larger than 1 MiB"}])
            return path.read_bytes().decode("utf-8-sig"), str(path)
        except FileNotFoundError:
            raise TctError(
                ErrorCode.profile_validation,
                f"the base has no local profile ({path})",
                "Create .tct/profile.md, or set `profile` in .tct/kb.toml to a built-in id.",
            ) from None
        except UnicodeDecodeError as exc:
            raise _invalid(str(path), [{"pointer": "", "message": "not valid UTF-8"}]) from exc
    known = builtin_ids()
    if ref not in known:
        raise TctError(
            ErrorCode.profile_validation,
            f"unknown profile {ref!r}",
            f"Built-in profiles: {', '.join(known)}; or 'local' for .tct/profile.md.",
            {"profile": ref, "errors": [{"pointer": "", "message": f"unknown profile {ref!r}"}]},
        )
    return resources.files("telcontar").joinpath("profiles", f"{ref}.md").read_text("utf-8"), ref


def _load(ref: str, root: Path | None, chain: tuple[str, ...]) -> Profile:
    text, name = _read(ref, root)
    return _resolve(text, name, (*chain, ref))


def local_profile(text: str, name: str = "profile.md") -> Profile:
    """The profile a ``.tct/profile.md`` holding ``text`` would give, checked as ``load_profile``
    checks it (header, ``extends``, merge, types), before anything is written."""
    return _resolve(text, name, (LOCAL,))


def _resolve(text: str, name: str, chain: tuple[str, ...]) -> Profile:
    """``chain``: the refs loaded so far, this one last."""
    doc, body, raw = parse_document(text, name)
    lineage: tuple[str, ...]
    if doc.extends is None:
        effective, merged_body, lineage = doc, body, (doc.id,)
    else:
        if doc.extends in chain or len(chain) > MAX_DEPTH or doc.extends == LOCAL:
            raise _invalid(
                name,
                [{"pointer": "/extends", "message": f"cannot extend {doc.extends!r} here"}],
                "A profile extends a built-in one, to a depth of 8, with no cycle.",
            )
        parent = _load(doc.extends, None, chain)
        merged = _merge(
            parent.doc.model_dump(mode="json", by_alias=True, exclude_defaults=True), raw
        )
        effective = _validate(merged, name)
        merged_body = "\n\n".join(part for part in (parent.body, body) if part)
        lineage = (*parent.lineage, doc.id)
    if not effective.document_types:
        raise _invalid(
            name, [{"pointer": "/document_types", "message": "a profile needs at least one type"}]
        )
    return Profile(effective, merged_body, lineage)
