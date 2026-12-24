"""The model settings telcontar 1.x left in ``~/.telcontar/config.env``: read, never written.

``tct migrate`` and the setup wizard offer them again. The key is not here: only the keyring holds
it (``KeyStore.read_legacy_1x``).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from telcontar.core.safety.keystore import PROVIDER_ID


def provider_id(base_url: str) -> str:
    """A provider id from the host of the 1.x endpoint: ``azure``, ``mammouth`` or a name made of
    the host."""
    host = (urlparse(base_url).hostname or "").lower()
    for known in ("azure", "mammouth", "openai"):
        if known in host:
            return known
    name = "".join(ch if ch.isalnum() else "-" for ch in host).strip("-")[:62]
    return name if PROVIDER_ID.match(name) else "openai-compatible"


def read_1x_settings(directory: Path) -> dict[str, str]:
    """The ``KEY=value`` lines of the 1.x ``config.env`` (upper-case keys); empty if absent."""
    try:
        text = (directory / "config.env").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    found = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            found[key.strip().upper()] = value.strip()
    return found
