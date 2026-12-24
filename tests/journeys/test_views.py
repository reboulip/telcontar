"""The daemon's local page in a real browser: it renders and approves under its CSP, with no
violation, no eval and no request to another origin. Skipped without a browser, unless
``TCT_REQUIRE_BROWSER`` is set (CI)."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient
from tests.daemon.conftest import daemon_home
from tests.support.scan import build_tree

playwright = pytest.importorskip("playwright.async_api")

__all__ = ["daemon_home"]


def _launch_options() -> dict[str, Any]:
    if found := shutil.which("chromium"):
        return {"executable_path": found}
    return {"channel": "chrome"}


async def test_the_local_page_shows_the_plan_and_approves_it(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    async with playwright.async_playwright() as driver:
        try:
            browser = await driver.chromium.launch(**_launch_options())
        except playwright.Error as exc:
            if os.environ.get("TCT_REQUIRE_BROWSER"):
                raise
            pytest.skip(f"no browser: {str(exc).splitlines()[0]}")
        async with DaemonClient(daemon_home, client="cli") as client:
            await client.call("kb.init", {"path": str(base)})
            kb = (await client.open_kb(base))["kb_id"]
            job = await client.call("kb.scan", {"kb": kb})
            await client.job_wait(job["job_id"])
            plan_id = (await client.call("plan.create", {"kb": kb, "title": "tidy"}))["plan_id"]
            ops = [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "Archive"}]
            await client.call("plan.add_ops", {"kb": kb, "plan_id": plan_id, "ops": ops})
            url = (await client.call("view.link", {"kb": kb, "view": "plan", "id": plan_id}))["url"]

            page = await browser.new_page()
            problems: list[str] = []
            origin = url.split("/ui/")[0]
            page.on("console", lambda m: m.type == "error" and problems.append(m.text))
            page.on("pageerror", lambda e: problems.append(str(e)))
            page.on(
                "request",
                lambda r: r.url.startswith(origin) or problems.append(f"request to {r.url}"),
            )
            await page.add_init_script(
                "document.addEventListener('securitypolicyviolation',"
                " e => console.error('CSP ' + e.violatedDirective))"
            )
            await page.goto(url)
            await playwright.expect(page.get_by_test_id("title")).to_have_text("tidy")
            assert "?t=" not in page.url
            await page.get_by_test_id("approve").click()
            # approving applies: the reload may already see the job
            await playwright.expect(page.get_by_test_id("state")).to_have_text(
                re.compile("Approved|Being applied|Applied")
            )
            assert problems == []
        await browser.close()


async def test_the_app_page_runs_under_its_csp_and_opens_a_plan(
    daemon_home: TctHome, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    fake = tmp_path / "fakehome"  # the setup wizard looks for AI runtimes in the home folder
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(fake))
    monkeypatch.setenv("APPDATA", str(fake / "AppData"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake / ".config"))
    async with playwright.async_playwright() as driver:
        try:
            browser = await driver.chromium.launch(**_launch_options())
        except playwright.Error as exc:
            if os.environ.get("TCT_REQUIRE_BROWSER"):
                raise
            pytest.skip(f"no browser: {str(exc).splitlines()[0]}")
        async with DaemonClient(daemon_home, client="cli") as client:
            await client.call("kb.init", {"path": str(base)})
            kb = (await client.open_kb(base))["kb_id"]
            await client.call("plan.create", {"kb": kb, "title": "tidy"})
            await client.call("settings.save", {"check_updates": False})  # no test asks GitHub
            url = (await client.call("app.link", {}))["url"]

            page = await browser.new_page()
            problems: list[str] = []
            origin = url.split("/app")[0]
            page.on("console", lambda m: m.type == "error" and problems.append(m.text))
            page.on("pageerror", lambda e: problems.append(str(e)))
            page.on(
                "request",
                lambda r: r.url.startswith(origin) or problems.append(f"request to {r.url}"),
            )
            await page.add_init_script(
                "document.addEventListener('securitypolicyviolation',"
                " e => console.error('CSP ' + e.violatedDirective))"
            )
            await page.goto(url)
            await page.get_by_role("button", name="English").click()  # the first run: the wizard
            boxes = page.locator('[data-testid="setup"] input[type="checkbox"]:not(:disabled)')
            for box in await boxes.all():  # no runtime, no download: the language only
                await box.uncheck()
            await page.get_by_test_id("setup-plan").click()
            await playwright.expect(page.get_by_test_id("setup-changes")).to_contain_text(
                "Save the language (en)"
            )
            await page.get_by_test_id("setup-apply").click()
            await page.get_by_test_id("setup-finish").click()
            await page.get_by_test_id("base-picker").select_option(kb)
            await page.get_by_test_id("nav-plans").click()
            await page.get_by_text("tidy", exact=True).click()
            await playwright.expect(page.get_by_test_id("title")).to_have_text("tidy")
            assert "?t=" not in page.url and f"#/{kb}/plans/" in page.url
            await page.reload()  # the tab keeps its session, the code is spent
            await playwright.expect(page.get_by_test_id("title")).to_have_text("tidy")
            assert problems == []
        await browser.close()


async def test_the_subgraph_draws_under_its_csp_and_opens_a_record(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    from telcontar.core.commands.subgraph import seed_of

    base = tmp_path / "base"
    build_tree(base, 3)
    async with playwright.async_playwright() as driver:
        try:
            browser = await driver.chromium.launch(**_launch_options())
        except playwright.Error as exc:
            if os.environ.get("TCT_REQUIRE_BROWSER"):
                raise
            pytest.skip(f"no browser: {str(exc).splitlines()[0]}")
        async with DaemonClient(daemon_home, client="cli") as client:
            await client.call("kb.init", {"path": str(base)})
            kb = (await client.open_kb(base))["kb_id"]
            job = await client.call("kb.scan", {"kb": kb})
            await client.job_wait(job["job_id"])
            docs = (await client.call("doc.list", {"kb": kb, "limit": 10}))["items"]
            seed = seed_of([d["doc_id"] for d in docs])
            url = (await client.call("view.link", {"kb": kb, "view": "subgraph", "id": seed}))[
                "url"
            ]

            page = await browser.new_page()
            problems: list[str] = []
            origin = url.split("/ui/")[0]
            page.on("console", lambda m: m.type == "error" and problems.append(m.text))
            page.on("pageerror", lambda e: problems.append(str(e)))
            page.on(
                "request",
                lambda r: r.url.startswith(origin) or problems.append(f"request to {r.url}"),
            )
            await page.add_init_script(
                "document.addEventListener('securitypolicyviolation',"
                " e => console.error('CSP ' + e.violatedDirective))"
            )
            await page.goto(url)
            first = docs[0]
            await page.get_by_test_id(f"node-{first['doc_id']}").click()
            await playwright.expect(page.get_by_test_id("panel")).to_contain_text(first["path"])
            assert await page.locator(".graph canvas").count() > 0  # Cytoscape drew
            assert problems == []
        await browser.close()


async def test_the_dashboard_draws_its_map_under_its_csp(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = tmp_path / "base"
    build_tree(base, 3)
    async with playwright.async_playwright() as driver:
        try:
            browser = await driver.chromium.launch(**_launch_options())
        except playwright.Error as exc:
            if os.environ.get("TCT_REQUIRE_BROWSER"):
                raise
            pytest.skip(f"no browser: {str(exc).splitlines()[0]}")
        async with DaemonClient(daemon_home, client="cli") as client:
            await client.call("kb.init", {"path": str(base)})
            kb = (await client.open_kb(base))["kb_id"]
            job = await client.call("kb.scan", {"kb": kb})
            await client.job_wait(job["job_id"])
            asked = {"kb": kb, "view": "dashboard", "id": "current"}
            url = (await client.call("view.link", asked))["url"]

            page = await browser.new_page()
            problems: list[str] = []
            page.on("console", lambda m: m.type == "error" and problems.append(m.text))
            page.on("pageerror", lambda e: problems.append(str(e)))
            await page.add_init_script(
                "document.addEventListener('securitypolicyviolation',"
                " e => console.error('CSP ' + e.violatedDirective))"
            )
            await page.goto(url)
            await playwright.expect(page.get_by_test_id("documents")).to_contain_text("3")
            assert await page.locator("[data-testid=map] rect").count() > 0
            assert problems == []
        await browser.close()
