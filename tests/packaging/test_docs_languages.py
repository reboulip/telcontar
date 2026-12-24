"""The check of the language links of the documentation site (scripts/check_docs_languages.py)."""

from __future__ import annotations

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
