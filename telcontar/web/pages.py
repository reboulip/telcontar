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
        "img-src data:; font-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )


_EXPIRED = {
    "en": ("This link has expired", "Ask your assistant for a new one, or run tct app."),
    "fr": (
        "Ce lien n'est plus valable",
        "Demandez-en un nouveau à votre assistant, ou lancez tct app.",
    ),
    "de": (
        "Dieser Link ist abgelaufen",
        "Bitten Sie Ihren Assistenten um einen neuen, oder starten Sie tct app.",
    ),
}


def expired(accept_language: str) -> str:
    """What a person sees for a link that is wrong or too old, in the browser's language."""
    lang = accept_language[:2].lower()
    title, hint = _EXPIRED.get(lang, _EXPIRED["en"])
    return f"""<!doctype html>
<html lang="{lang if lang in _EXPIRED else "en"}"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>telcontar</title>
<style>
body {{ display: grid; place-content: center; min-height: 100vh; margin: 0; padding: 24px;
  box-sizing: border-box; background: #0e1116; color: #dde2ea; text-align: center;
  font: 16px/1.5 Roboto, "Segoe UI", system-ui, sans-serif; }}
h1 {{ margin: 0 0 8px; font: 600 24px/1.3 "Trajan Pro", "Palatino Linotype", Georgia, serif; }}
p {{ margin: 0; color: #aeb6c4; }}
</style>
<h1>{title}</h1><p>{hint}</p></html>"""
