"""Domain profiles v2 (Phase 30, ``specs/profiles.md``): a Markdown file with a YAML header.

``load_profile(ref, root=...)`` gives the effective profile of a base (``extends`` applied);
``convert_toml`` turns a 1.x TOML profile into this format. Code lives here; the built-in
profiles themselves are data files in ``telcontar/profiles/*.md``.
"""

from telcontar.core.profiles.convert import convert_toml
from telcontar.core.profiles.loader import (
    LOCAL,
    Profile,
    builtin_ids,
    dump_document,
    load_profile,
    parse_document,
)
from telcontar.core.profiles.model import ProfileDoc, label_text, schema_text

__all__ = [
    "LOCAL",
    "Profile",
    "ProfileDoc",
    "builtin_ids",
    "convert_toml",
    "dump_document",
    "label_text",
    "load_profile",
    "parse_document",
    "schema_text",
]
