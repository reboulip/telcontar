"""YAML read and write for the files of a base that a person edits and a colleague can send:
profiles, taxonomies, policies. Anchors and aliases are refused (no alias bomb); callers refuse a
file over ``MAX_BYTES`` before parsing it."""

from __future__ import annotations

from typing import Any

import yaml

MAX_BYTES = 1 << 20


class _NoAliasLoader(yaml.SafeLoader):
    def compose_node(self, parent: Any, index: Any) -> Any:
        event = self.peek_event()
        if isinstance(event, yaml.events.AliasEvent) or getattr(event, "anchor", None):
            raise yaml.constructor.ConstructorError(
                None, None, "anchors and aliases are not allowed", event.start_mark
            )
        return super().compose_node(parent, index)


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
    return yaml.load(text, Loader=_NoAliasLoader)  # noqa: S506 - SafeLoader subclass


def dump(data: Any) -> str:
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=120)
