"""Check the language links of the built documentation site (#92).

Usage: python scripts/check_docs_languages.py <site dir>

The site is served under /telcontar/. That path is written here, not read from mkdocs.yml: a wrong
``site_url`` there gives links that leave the site, and this check must see them.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote, urljoin

BASE = "/telcontar/"
LANGUAGES = {"en", "fr", "de"}


def problems(site: Path) -> list[str]:
    pages = sorted(site.rglob("*.html"))
    found = [] if pages else [f"no page in {site}"]
    for page in pages:
        rel = page.relative_to(site).as_posix()
        links: dict[str, str] = {}
        for tag in re.findall(r"<a\b[^>]*\bhreflang=[^>]*>", page.read_text(encoding="utf-8")):
            attributes = dict(re.findall(r'(\w+)="([^"]*)"', tag))
            links[attributes.get("hreflang", "")] = attributes.get("href", "")
        if set(links) != LANGUAGES:
            found.append(f"{rel}: links to {sorted(links)}, not to {sorted(LANGUAGES)}")
        for language, href in links.items():
            target = unquote(urljoin(BASE + rel, href).split("#")[0])
            file = site / target.removeprefix(BASE)
            if not target.startswith(BASE):
                found.append(f"{rel}: the {language} link leaves the site: {href}")
            elif not (file / "index.html" if target.endswith("/") else file).is_file():
                found.append(f"{rel}: the {language} link has no page: {href}")
    return found


if __name__ == "__main__":
    failures = problems(Path(sys.argv[1]))
    print("\n".join(failures) or "every page links to its three languages")
    sys.exit(bool(failures))
