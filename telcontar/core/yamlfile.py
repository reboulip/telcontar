"""YAML read and write for the files of a base that a person edits and a colleague can send:
profiles, taxonomies, policies. Anchors and aliases are refused (no alias bomb); callers refuse a
file over ``MAX_BYTES`` before parsing it."""

from __future__ import annotations

from typing import Any

import yaml

MAX_BYTES = 1 << 20


# The libyaml loader is about six times faster; a PyYAML built without it has only the other one.
_Loader: Any = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class _Dumper(yaml.SafeDumper):
    """A text with several lines is written as a ``|`` block, which a person can read and edit."""


_Dumper.add_representer(
    str,
    lambda dumper, value: dumper.represent_scalar(
        "tag:yaml.org,2002:str", value, style="|" if "\n" in value else None
    ),
)


def load(text: str) -> Any:
    """Parse ``text``; raise ``yaml.YAMLError``."""
    for event in yaml.parse(text, Loader=_Loader):
        if isinstance(event, yaml.events.AliasEvent) or getattr(event, "anchor", None):
            mark: Any = event.start_mark
            raise yaml.constructor.ConstructorError(
                None, None, "anchors and aliases are not allowed", mark
            )
    return yaml.load(text, Loader=_Loader)  # noqa: S506 - a safe loader


def dump(data: Any) -> str:
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=120)
