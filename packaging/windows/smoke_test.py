"""Smoke-test a frozen tct build: ``python packaging/windows/smoke_test.py dist/telcontar``.

Checks what a unit test cannot: that the bundle starts, reports its version, reads Office and PDF
files in its reader process, runs a real ``init`` and ``scan`` on a small folder, opens the graph, answers an MCP handshake (tools and the view
resources), runs ``tct setup`` against a local fake model (so the embedded runtime's imports load), has that
model call a tool, and ships the skills that ``tct install`` copies. Exits non-zero on any failure.

Run it in the project env, from a repository checkout (it uses the MCP client and
tests/support/fake_llm.py). Its one change outside a temporary folder is the fake provider's key in
the OS keyring, which ``tct uninstall setup`` removes again at the end. A machine with no OS keyring
(a headless Linux box, never Windows) skips the ``tct setup`` and the tool call checks.
"""

import asyncio
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import keyring
import openpyxl
import pypdfium2
from keyring.backends.fail import Keyring as NoKeyring
from mcp import Client, StdioServerParameters
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository root, for tests/
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, Step, Turn  # noqa: E402

REQUIRED_TOOLS = {"kb_status", "graph_query", "doc_text"}
VIEW = "ui://tct/dashboard"  # an MCP Apps resource: its HTML file must be in the bundle


def _run(exe: Path, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    out = subprocess.run(
        [str(exe), *args], capture_output=True, text=True, timeout=180, env=env, check=False
    )
    if out.returncode != 0:
        sys.exit(
            f"FAIL: tct {' '.join(args)} exited {out.returncode}: {out.stdout!r} {out.stderr!r}"
        )
    return out


def _reads(exe: Path, env: dict[str, str]) -> None:
    """The bundled readers and their libraries load, asked the way the daemon asks them."""
    book, page = io.BytesIO(), io.BytesIO()
    openpyxl.Workbook().save(book)
    pdf = pypdfium2.PdfDocument.new()
    pdf.new_page(100, 100)
    pdf.save(page)
    picture = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(picture, "PNG")
    files = {".xlsx": book.getvalue(), ".pdf": page.getvalue(), ".html": b"<p>a</p>", ".xls": b"x"}
    asked = b"".join(
        json.dumps({"job": "text", "suffix": suffix, "size": len(data)}).encode() + b"\n" + data
        for suffix, data in files.items()
    )
    image = {"job": "image", "suffix": ".png", "size": picture.tell(), "page": 1}
    asked += json.dumps(image).encode() + b"\n" + picture.getvalue()
    # No such model: "corrupt" says that numpy, yaml and onnxruntime are there, "broken" that one is not.
    scan = {**image, "job": "ocr", "model": ["none"] * 3}
    asked += json.dumps(scan).encode() + b"\n" + picture.getvalue()
    out = subprocess.run(
        [str(exe), "_read-files"],
        input=asked,
        capture_output=True,
        timeout=180,
        env=env,
        check=True,
    )
    ready, *answers = [json.loads(line) for line in out.stdout.splitlines()]
    # The .xls is not one: "corrupt" says that its library is there, "broken" that it is not.
    if ready != {"ready": True} or [next(iter(a)) for a in answers] != [
        *["result"] * 3,
        "failed",
        "result",
        "failed",
    ]:
        sys.exit(f"FAIL: the reader process answered {out.stdout!r}")
    print("ok: the reader process reads Office, PDF, HTML and image files")


async def _handshake(exe: Path, env: dict[str, str], cwd: Path) -> tuple[set[str], set[str]]:
    params = StdioServerParameters(command=str(exe), args=["mcp"], env=env, cwd=str(cwd))
    async with Client(params) as client:
        tools = {t.name for t in (await client.list_tools()).tools}
        resources = {str(r.uri) for r in (await client.list_resources()).resources}
    return tools, resources


def _read_once(turn: Turn) -> Step | str:
    """The fake model: read the document of the batch, then answer."""
    if turn.results or not turn.tools:
        return FINAL_TEXT
    item = json.loads(turn.prompt.split("\n\n", 1)[1])["items"][0]
    return "doc_text", {"doc": item["doc_id"]}


def _embedded(exe: Path, root: Path, base: Path, env: dict[str, str]) -> None:
    """``tct setup`` with a provider on a local fake model: its check imports Pydantic AI. Then a
    run where the model calls a tool: the MCP client loads more to check the result."""
    answers = root / "answers.toml"
    try:
        with FakeLLM(_read_once) as fake:
            answers.write_text(
                f'[provider]\nid = "smoke"\nbase_url = "{fake.url}"\nmodel = "fake-model"\n'
                'key_env = "TCT_SMOKE_KEY"\n',
                encoding="utf-8",
            )
            keyed = {**env, "TCT_SMOKE_KEY": "sk-smoke-test"}
            done = json.loads(
                _run(exe, "setup", "--answers", str(answers), "--json", env=keyed).stdout
            )["done"]
            _run(exe, "analyze", "--kb", str(base), "--run", "--yes", "--json", env=keyed)
            answered = [value for r in fake.requests for _, value in r["turn"].results]
        notes = [n for step in done if step["name"] == "check" for n in step["notes"]]
        if not any("fake-model answers" in n for n in notes):
            sys.exit(f"FAIL: tct setup check: {notes}")
        print("ok: tct setup, the model check answers")
        if not any(isinstance(a, dict) and a.get("fragments") for a in answered):
            sys.exit(f"FAIL: the embedded runtime read no document: {answered}")
        print("ok: tct analyze --run, the model calls a tool")
    finally:
        _run(exe, "uninstall", "setup", env=env)  # takes the key out of the OS keyring


def _checks(exe: Path, root: Path, base: Path, env: dict[str, str]) -> None:
    _run(exe, "init", str(base), "--json", env=env)
    _run(exe, "scan", "--kb", str(base), "--json", env=env)
    status = json.loads(_run(exe, "status", "--kb", str(base), "--json", env=env).stdout)
    if not status:
        sys.exit("FAIL: empty status")
    print("ok: init, scan and status")
    _run(exe, "rebuild", "--graph", "--kb", str(base), env=env)  # imports the graph engine
    print("ok: rebuild --graph")

    tools, resources = asyncio.run(asyncio.wait_for(_handshake(exe, env, base), 180))
    if missing := REQUIRED_TOOLS - tools:
        sys.exit(f"FAIL: tct mcp lists no {sorted(missing)} among {sorted(tools)}")
    if VIEW not in resources:
        sys.exit(f"FAIL: tct mcp lists no {VIEW} among {sorted(resources)}")
    print(f"ok: MCP handshake, {len(tools)} tools, {len(resources)} resources")

    if sys.platform != "win32" and isinstance(keyring.get_keyring(), NoKeyring):
        print(
            "skip: tct setup and analyze --run, this machine has no OS keyring"
        )  # a headless Linux box
    else:
        _embedded(exe, root, base, env)

    home = root / "userhome"
    (home / ".claude").mkdir(parents=True)  # Claude Code is found
    out = _run(
        exe,
        "install",
        "claude-code",
        "--dry-run",
        "--json",
        env={**env, "HOME": str(home), "USERPROFILE": str(home)},
    )
    changes = [c for r in json.loads(out.stdout)["results"] for c in r["changes"]]
    skills = [c for c in changes if c.endswith("SKILL.md")]
    if not skills:
        sys.exit(f"FAIL: tct install claude-code would copy no skill: {changes}")
    print(f"ok: tct install claude-code would copy {len(skills)} skills")


def main() -> None:
    bundle = Path(sys.argv[1]).resolve()
    exe = bundle / ("tct.exe" if sys.platform == "win32" else "tct")
    if not exe.is_file():
        sys.exit(f"FAIL: {exe} not found")

    # shortcut: the daemon may still be exiting when the folder goes; ignore that, never fail on it
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        base = root / "base"
        base.mkdir()
        (base / "note.txt").write_text("hello from the smoke test\n", encoding="utf-8")
        env = {**os.environ, "TCT_HOME": str(root / "home")}

        out = _run(exe, "--version", env=env)
        if not out.stdout.startswith("tct "):
            sys.exit(f"FAIL: unexpected --version output {out.stdout!r}")
        print(f"ok: {out.stdout.strip()}")

        _reads(exe, env)
        try:
            _checks(exe, root, base, env)
        finally:  # its files stay open until it ends, and the next step moves the bundle: wait
            subprocess.run(
                [str(exe), "daemon", "--stop-all"], env=env, capture_output=True, timeout=60
            )


if __name__ == "__main__":
    main()
