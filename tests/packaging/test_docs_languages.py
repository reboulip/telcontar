"""The check of the language links of the documentation site (scripts/check_docs_languages.py)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_docs_languages.py"


def _site(folder: Path, french: str) -> Path:
    for page, up in (("", "./"), ("fr/", "../"), ("de/", "../")):
        links = {"en": up, "fr": french if not page else f"{up}fr/", "de": f"{up}de/"}
        (folder / page).mkdir(exist_ok=True)
        (folder / page / "index.html").write_text(
            "".join(f'<a href="{href}" hreflang="{lang}">' for lang, href in links.items()),
            encoding="utf-8",
        )
    return folder


@pytest.mark.parametrize(
    ("french", "said"),
    [
        ("./fr/", ""),
        ("/telcontar/fr/", ""),
        ("/fr/", "index.html: the fr link leaves the site: /fr/"),
        ("./it/", "index.html: the fr link has no page: ./it/"),
    ],
)
def test_a_language_link_stays_on_the_site_and_has_a_page(
    tmp_path: Path, french: str, said: str
) -> None:
    ran = subprocess.run(
        [sys.executable, str(SCRIPT), str(_site(tmp_path, french))],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert ran.returncode == bool(said), ran.stdout + ran.stderr
    assert said in ran.stdout


def _code(page: Path) -> set[str]:
    text = re.sub(r"```.*?```", "", page.read_text(encoding="utf-8"), flags=re.DOTALL)
    return {re.sub(r"\s+", " ", span) for span in re.findall(r"`[^`]+`", text)}


@pytest.mark.parametrize("lang", ["fr", "de"])
@pytest.mark.parametrize("page", ["mcp-tools", "profile-schema"])
def test_a_translated_reference_page_names_the_same_tools_keys_and_codes(
    page: str, lang: str
) -> None:
    folder = SCRIPT.parents[1] / "docs" / "reference"
    english, translated = _code(folder / f"{page}.md"), _code(folder / f"{page}.{lang}.md")
    assert translated == english
