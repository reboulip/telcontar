"""The built view pages (``views/`` builds them into ``telcontar/web/views/``) and their
content security policy. Light imports: the MCP server reads the pages at startup."""

from __future__ import annotations

import base64
import hashlib
import re
from importlib import resources

_SCRIPT = re.compile(r"<script[^>]*>(.*?)</script>", re.DOTALL)


def page_names() -> list[str]:
    folder = resources.files("telcontar").joinpath("web", "views")
    return sorted(f.name[:-5] for f in folder.iterdir() if f.name.endswith(".html"))


def html(name: str) -> str:
    source = resources.files("telcontar").joinpath("web", "views", f"{name}.html")
    return source.read_text(encoding="utf-8")


def csp(page: str) -> str:
    """Only the page's own inline scripts run (by hash), no eval, no other origin."""
    hashes = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()}'"
        for body in _SCRIPT.findall(page)
    )
    return (
        f"default-src 'none'; script-src {hashes}; style-src 'unsafe-inline'; connect-src 'self'; "
        "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
