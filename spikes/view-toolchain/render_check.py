"""Render both variants as a local page and inside the ext-apps basic host, and click through.

Needs: both variants built, host/fetch_host.py run, the POC-2 venv, Chromium at CHROMIUM (default
/usr/bin/chromium). The ext-apps host uses the fixed ports 8080 and 8081.
"""

import argparse
import json
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from serve_local import LocalView

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = HERE / ".cache"
POC2 = HERE.parent / "mcp-sdk-v2"
IMG = ROOT / "docs" / "developer" / "v2" / "poc" / "img"
CHROMIUM = os.environ.get("CHROMIUM", "/usr/bin/chromium")
VARIANTS = {name: HERE / name / "dist" / "index.html" for name in ("preact", "htmx-alpine")}
PLAN_ID = "plan-sirh-001"
HOST_PORTS = (8080, 8081)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def listening(port: int) -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


@contextmanager
def process(args: list[str], ports: tuple[int, ...], log: Path, **env: str):
    for port in ports:
        if listening(port):
            raise SystemExit(f"port {port} is already in use")
    with log.open("w", encoding="utf-8") as out:
        proc = subprocess.Popen(
            args, env=os.environ | env, stdout=out, stderr=subprocess.STDOUT, text=True
        )
        try:
            deadline = time.time() + 30
            while not all(listening(port) for port in ports):
                if proc.poll() is not None or time.time() > deadline:
                    raise SystemExit(f"{args[:2]} did not start; see {log}")
                time.sleep(0.1)
            yield proc
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()


def journey(page, view, kind: str, shot: Path) -> dict:
    """The same steps for every variant and both adapters."""
    started = time.perf_counter()
    expect(view.get_by_test_id("title")).to_contain_text(f"{PLAN_ID} ({kind})", timeout=20000)
    shown_ms = round((time.perf_counter() - started) * 1000)
    expect(view.get_by_test_id("summary")).to_contain_text("6 ops")
    expect(view.get_by_test_id("checks")).to_contain_text("long_paths")
    page.wait_for_timeout(600)  # the host animates the iframe height
    page.screenshot(path=shot, full_page=True)

    tree = view.get_by_test_id("tree-after")
    source = tree.locator('li[data-kind="file"][data-path^="Vrac/"]').first
    moved = source.get_attribute("data-path")
    name = moved.rsplit("/", 1)[1]
    source.drag_to(tree.locator('li[data-path="Contrats"]'))
    expect(view.get_by_test_id("edits")).to_contain_text("-> Contrats")
    expect(tree.locator(f'li[data-path="Contrats/{name}"]')).to_have_count(1)
    expect(view.get_by_test_id("approve")).to_be_disabled()
    view.get_by_test_id("reset-edits").click()
    expect(tree.locator(f'li[data-path="{moved}"]')).to_have_count(1)
    expect(view.get_by_test_id("approve")).to_be_enabled()

    view.get_by_test_id("include-op-3").uncheck()
    view.get_by_test_id("approve").click()
    expect(view.get_by_test_id("result")).to_contain_text("Plan approved. Excluded: op-3.")
    expect(view.get_by_test_id("approve")).to_be_disabled()
    return {"shown_ms": shown_ms, "drag_and_drop": True, "approved": True}


def status(url: str, data: bytes | None = None, **headers: str) -> int:
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def refusals(server: LocalView) -> dict:
    """The local server's checks (app-runtime.md, acceptance 4)."""
    plan = f"{server.origin}/api/plan/{PLAN_ID}"
    good = f"{plan}?t={server.token}"
    post = f"{plan}/decision?t={server.token}"
    body = json.dumps({"decision": "approve", "confirm_token": "wrong"}).encode()
    json_type = {"Content-Type": "application/json"}
    got = {
        "no_token": status(plan),
        "wrong_token": status(f"{plan}?t=nope"),
        "foreign_origin": status(good, Origin="http://evil.example"),
        "foreign_host": status(good, Host="evil.example"),
        "post_without_origin": status(post, body, **json_type),
        "wrong_confirm_token": status(post, body, Origin=server.origin, **json_type),
        "with_token": status(good),
    }
    expected = dict.fromkeys(got, 403) | {"wrong_confirm_token": 409, "with_token": 200}
    assert got == expected, got
    return got


def watch(page) -> list[str]:
    problems: list[str] = []
    page.on(
        "console",
        lambda m: problems.append(m.text) if m.type == "error" or "[csp]" in m.text else None,
    )
    page.on(
        "response",
        lambda r: problems.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None,
    )
    page.on("pageerror", lambda error: problems.append(f"pageerror: {error}"))
    page.add_init_script(
        "document.addEventListener('securitypolicyviolation', e => "
        "console.log('[csp] ' + e.violatedDirective + ' ' + e.blockedURI))"
    )
    return problems


def run_local(browser, name: str, view: Path) -> dict:
    server = LocalView(view)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    page = browser.new_page(viewport={"width": 1000, "height": 700})
    try:
        checked = refusals(server)
        problems = watch(page)
        external: list[str] = []
        page.on(
            "request",
            lambda r: None if r.url.startswith(server.origin) else external.append(r.url),
        )
        page.goto(server.url)
        out = journey(page, page, "local", IMG / f"view-toolchain-{name}-local.png")
        assert server.plan["state"] == "approved" and server.excluded == ["op-3"]
        return out | {"refusals": checked, "external_requests": external, "console": problems}
    finally:
        page.close()
        server.shutdown()
        server.server_close()


def run_host(browser, name: str, view: Path, app_tools: str = "always") -> dict:
    port = free_port()
    trace = CACHE / f"trace-{name}.jsonl"
    trace.unlink(missing_ok=True)
    server = [
        str(POC2 / ".venv" / "bin" / "python"),
        str(POC2 / "server.py"),
        *("--transport", "http", "--port", str(port), "--app-tools", app_tools),
        *("--view-html", str(view), "--trace", str(trace)),
    ]
    host = ["node", str(HERE / "host" / "_build" / "basic-host" / "serve.ts")]
    servers = json.dumps([f"http://127.0.0.1:{port}/mcp"])
    with (
        process(server, (port,), CACHE / f"mcp-{name}.log"),
        process(host, HOST_PORTS, CACHE / f"host-{name}.log", SERVERS=servers),
    ):
        page = browser.new_page(viewport={"width": 1000, "height": 700})
        try:
            problems = watch(page)
            page.goto("http://localhost:8080/?tool=plan_preview&theme=hide")
            expect(page.locator("select").nth(1)).to_have_value("plan_preview", timeout=20000)
            page.locator("textarea").fill(json.dumps({"plan_id": PLAN_ID}))
            page.get_by_role("button", name="Call Tool").click()
            frame = page.frame_locator("iframe").frame_locator("iframe")
            out = journey(page, frame, "bridge", IMG / f"view-toolchain-{name}-host.png")
        finally:
            page.close()
    events = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
    calls = [e for e in events if e.get("target") == "plan_decide"]
    decisions = [e for e in events if e["event"] == "decision"]
    assert len(calls) == 1 and decisions[0]["decision"] == "approve", (calls, decisions)
    return out | {"server_saw": "tools/call plan_decide, decision=approve", "console": problems}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=sorted(VARIANTS), action="append")
    parser.add_argument("--mode", choices=["local", "host"], action="append")
    parser.add_argument(
        "--app-tools",
        choices=["always", "auto"],
        default="always",
        help="host mode: the POC-2 server flag; auto hides plan_decide from non-Apps clients",
    )
    args = parser.parse_args()
    IMG.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(exist_ok=True)
    results: dict[str, dict] = {}
    runners = {"local": run_local, "host": partial(run_host, app_tools=args.app_tools)}
    failed = False
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=CHROMIUM)
        results["chromium"] = {"version": browser.version}
        for name in args.variant or VARIANTS:
            for mode in args.mode or runners:
                key = f"{name}/{mode}"
                started = time.perf_counter()
                try:
                    results[key] = {"ok": True} | runners[mode](browser, name, VARIANTS[name])
                except Exception as error:  # report every combination
                    failed = True
                    results[key] = {"ok": False, "error": str(error)[:1500]}
                results[key]["seconds"] = round(time.perf_counter() - started, 1)
                print(key, json.dumps(results[key], ensure_ascii=False), flush=True)
        browser.close()
    (CACHE / "render.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
