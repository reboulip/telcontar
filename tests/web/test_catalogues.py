"""The views: every language has every string, and the JS fixtures match the core models."""

from __future__ import annotations

import json
import re
from pathlib import Path

from telcontar.core.commands.bundles import BundleView
from telcontar.core.commands.plan import PreviewResult
from telcontar.core.commands.review import Review
from telcontar.core.views import VIEWS
from telcontar.web import pages

VIEWS_DIR = Path(__file__).resolve().parents[2] / "views"


def test_every_area_has_the_same_keys_in_each_language() -> None:
    files = sorted((VIEWS_DIR / "shared" / "strings").glob("*.json"))
    areas = {f.name.split(".")[0] for f in files}
    assert areas
    for area in areas:
        keys = {}
        for lang in ("en", "fr", "de"):
            path = VIEWS_DIR / "shared" / "strings" / f"{area}.{lang}.json"
            keys[lang] = set(json.loads(path.read_text(encoding="utf-8")))
        assert keys["en"] == keys["fr"] == keys["de"], area


def test_the_app_no_longer_says_dialogue() -> None:
    """The screen is "Conversations" (issue #95): one word for one thing."""
    for path in sorted((VIEWS_DIR / "shared" / "strings").glob("*.json")):
        for key, text in json.loads(path.read_text(encoding="utf-8")).items():
            assert not re.search(r"\bdialog(ue|s)?\b", str(text), re.I), f"{path.name}: {key}"


def test_every_view_has_its_built_page() -> None:
    assert {view.page for view in VIEWS.values()} <= set(pages.page_names())
    for name in pages.page_names():
        page = pages.html(name)
        assert "'sha256-" in pages.csp(page) and "unsafe-eval" not in pages.csp(page)


def test_the_plan_fixture_is_a_preview_result() -> None:
    fixture = VIEWS_DIR / "test" / "fixtures" / "plan-preview.json"
    PreviewResult.model_validate(json.loads(fixture.read_text(encoding="utf-8")))


def test_the_review_fixtures_are_review_results() -> None:
    for name in ("review", "capitalise"):
        fixture = VIEWS_DIR / "test" / "fixtures" / f"{name}.json"
        Review.model_validate(json.loads(fixture.read_text(encoding="utf-8")))


def test_the_bundle_fixture_is_a_bundle() -> None:
    fixture = VIEWS_DIR / "test" / "fixtures" / "bundle.json"
    BundleView.model_validate(json.loads(fixture.read_text(encoding="utf-8")))


def test_every_server_string_has_the_three_languages() -> None:
    from telcontar.mcp import strings
    from telcontar.mcp.apps import VIEW_LINK

    tables = {name: value for name, value in vars(strings).items() if name.isupper()}
    tables["VIEW_LINK"] = VIEW_LINK
    for name, table in tables.items():
        if isinstance(table, dict) and {"en", "fr", "de"} & set(table):
            assert set(table) == {"en", "fr", "de"}, name
            inner = [set(v) for v in table.values() if isinstance(v, dict)]
            assert all(keys == inner[0] for keys in inner), name
