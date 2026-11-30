"""POC-4 checks: no model, no network. FunctionModel / TestModel and the local stub.

Run: ``.venv/bin/python scripted_checks.py``. Results: ``.cache/checks.json``.
The server is the POC-2 server (``../mcp-sdk-v2``), consumed unchanged; its plans are simulated.
"""

import asyncio
import io
import json
import os
import re
import sys
import tempfile
import time
import warnings
from importlib.metadata import version
from pathlib import Path
from typing import Any

import keyring
import keystore
from fastmcp import Client
from fastmcp.client.elicitation import ElicitResult
from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from runtime import (
    POC2,
    build_agent,
    build_model,
    build_toolset,
    core_skill_capabilities,
    server_transport,
)
from stream_run import PROMPT, stream
from stub_llm import StubLLM

HERE = Path(__file__).resolve().parent
STATUS_URI = "tct://kb/status"
MODEL_TOOLS = {
    "kb_status",
    "kb_scan",
    "job_status",
    "job_cancel",
    "plan_create",
    "plan_add_ops",
    "plan_preview",
    "plan_apply",
}
RUNTIME_TOOLS = {"load_capability"}  # added by Pydantic AI for deferred skills
FORBIDDEN = re.compile(r"shell|bash|exec|command|python|file|script|write|delete|plan_decide")
SENTINELS = ["OPENAI_API_KEY", "LLM_API_KEY", "ANTHROPIC_API_KEY", "FAKE_ACCESS_TOKEN"]
REAL_DIRS = [
    Path.home() / part
    for part in (
        ".telcontar",
        ".local/share/python_keyring",
        ".local/share/telcontar",
        ".config/telcontar",
        ".local/share/fastmcp",
        ".config/fastmcp",
        ".fastmcp",
    )
]

results: list[dict[str, Any]] = []


def check(name: str, ok: bool, detail: Any = "") -> bool:
    results.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"  -- {str(detail)[:300]}"))
    return bool(ok)


def snapshot() -> dict[str, Any]:
    out = {}
    for root in REAL_DIRS:
        if root.exists():
            out[str(root)] = sorted(
                (str(p), p.stat().st_mtime_ns) for p in [root, *root.rglob("*")]
            )
        else:
            out[str(root)] = None
    return out


class Session:
    """One server process over stdio, with a trace file."""

    def __init__(self, tmp: Path, name: str, *args: str) -> None:
        self.trace = tmp / f"{name}.jsonl"
        env = {"HOME": str(tmp), "TCT_HOME": str(tmp)}
        self.transport = server_transport(env, "--trace", str(self.trace), *args)

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.trace.read_text("utf-8").splitlines()]


def approver(kind: str, seen: list[str]) -> Any:
    async def handler(message: str, response_type: Any, params: Any, context: Any) -> Any:
        seen.append(message)
        if kind == "accept":
            return {"approve": True, "note": "checked"}
        if kind == "no":
            return {"approve": False, "note": ""}
        return ElicitResult(action=kind)

    return handler


async def previewed_plan(toolset: MCPToolset) -> tuple[str, str]:
    from stub_llm import _sample_op

    plan_id = (await toolset.direct_call_tool("plan_create", {}))["plan_id"]
    await toolset.direct_call_tool("plan_add_ops", {"plan_id": plan_id, "ops": [_sample_op()]})
    preview = await toolset.direct_call_tool("plan_preview", {"plan_id": plan_id})
    return plan_id, preview["confirm_token"]


async def apply(toolset: MCPToolset, args: dict[str, Any]) -> tuple[bool, str]:
    try:
        return True, json.dumps(await toolset.direct_call_tool("plan_apply", args))
    except Exception as exc:  # ToolFailed carries the server's {code, message, hint}
        return False, str(exc)


async def surface(tmp: Path, mode: str) -> None:
    """Tools, prompts, resources, subscription, elicitation through MCPToolset."""
    tag = f"[{mode}]"
    asked: list[str] = []
    answer = {"kind": "accept"}
    updates: list[str] = []

    async def handler(*args: Any) -> Any:
        return await approver(answer["kind"], asked)(*args)

    session = Session(tmp, f"surface-{mode}", "--lang", "fr")
    if mode == "legacy":

        async def on_message(message: Any) -> None:
            root = getattr(message, "root", message)
            if type(root).__name__ == "ResourceUpdatedNotification":
                updates.append(str(root.params.uri))

        client = Client(
            session.transport,
            elicitation_handler=handler,
            message_handler=on_message,
            mode="legacy",
            init_timeout=30,
        )
        toolset = MCPToolset(
            client, id="telcontar", include_instructions=True, tool_error_behavior="failed"
        )
    else:
        toolset = build_toolset(session.transport, handler)

    started = time.perf_counter()
    async with toolset:
        connect_s = time.perf_counter() - started
        results.append(
            {"check": f"{tag} connect seconds", "ok": None, "detail": f"{connect_s:.2f}"}
        )
        listed = {t.name for t in await toolset.list_tools()}
        check(
            f"{tag} tools/list = the model-visible set, plan_decide hidden",
            listed == MODEL_TOOLS,
            listed,
        )
        check(
            f"{tag} server instructions received",
            bool(toolset.instructions) and "tct" in toolset.instructions.lower(),
            toolset.instructions,
        )
        status = await toolset.direct_call_tool("kb_status", {})
        check(f"{tag} tool call returns structured content", "documents" in status, status)

        prompts = await toolset.list_prompts()
        check(
            f"{tag} prompt listed with translated title",
            [(p.name, p.title) for p in prompts] == [("check", "Bilan de santé")],
            [(p.name, p.title) for p in prompts],
        )
        prompt = await toolset.get_prompt("check", {"instructions": "XYZZY"})
        check(f"{tag} prompt get with an argument", "XYZZY" in str(prompt.messages), prompt)

        uris = {str(r.uri) for r in await toolset.list_resources()}
        check(f"{tag} resources listed", {STATUS_URI, "ui://tct/plan"} <= uris, uris)
        body = await toolset.read_resource(STATUS_URI)
        check(f"{tag} resource read", "documents" in str(body), body)
        view = await toolset.read_resource_for_app("ui://tct/plan")
        check(
            f"{tag} ui:// view read with its MIME type",
            "mcp-app" in view["contents"][0]["mimeType"],
            view["contents"][0].get("mimeType"),
        )

        try:
            if mode == "legacy":
                await toolset.client.session.subscribe_resource(STATUS_URI)
                await toolset.direct_call_tool("kb_scan", {})
                async with asyncio.timeout(15):
                    while STATUS_URI not in updates:
                        await asyncio.sleep(0.05)
                check(f"{tag} resource subscription (resources/subscribe)", True)
            else:
                async with toolset.client.listen(resource_subscriptions=[STATUS_URI]) as sub:
                    await toolset.direct_call_tool("kb_scan", {})
                    async with asyncio.timeout(15):
                        event = await anext(sub)
                check(
                    f"{tag} resource subscription (subscriptions/listen)",
                    STATUS_URI in str(event),
                    event,
                )
        except Exception as exc:
            check(f"{tag} resource subscription", False, repr(exc))

        for kind in ("decline", "cancel", "no"):
            answer["kind"] = kind
            plan_id, token = await previewed_plan(toolset)
            ok, text = await apply(toolset, {"plan_id": plan_id, "confirm_token": token})
            check(
                f"{tag} elicitation {kind}: refused even with confirm_token",
                not ok and "plan_not_approved" in text,
                text,
            )
        answer["kind"] = "accept"
        plan_id, _ = await previewed_plan(toolset)
        before = len(asked)
        ok, text = await apply(toolset, {"plan_id": plan_id})
        check(
            f"{tag} elicitation accept: plan applied",
            ok and '"approved_by": "elicitation"' in text and len(asked) == before + 1,
            text,
        )

    requests = [e for e in session.events() if e["event"] == "request"]
    protocols = sorted({e["protocol_version"] for e in requests})
    expected = "2025-11-25" if mode == "legacy" else "2026-07-28"
    check(f"{tag} negotiated protocol {expected}", protocols == [expected], protocols)
    caps = next((e["capabilities"] for e in requests if e["capabilities"]), {})
    results.append({"check": f"{tag} client capabilities", "ok": None, "detail": json.dumps(caps)})


async def no_handler(tmp: Path) -> None:
    session = Session(tmp, "no-handler")
    toolset = build_toolset(session.transport, None)
    async with toolset:
        plan_id, token = await previewed_plan(toolset)
        ok, text = await apply(toolset, {"plan_id": plan_id})
        check(
            "no elicitation handler: approval_required",
            not ok and "approval_required" in text,
            text,
        )
        ok, text = await apply(toolset, {"plan_id": plan_id, "confirm_token": token})
        # This is the risk, recorded as a finding: the caller approves with a token it can read.
        check(
            "no elicitation handler: confirm_token alone then applies (two_step)",
            ok and "two_step" in text,
            text,
        )


def scripted_model(calls: list[tuple[str, dict[str, Any]]], infos: list[AgentInfo]) -> Any:
    """A FunctionModel that makes the given calls one by one, then answers."""

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        infos.append(info)
        step = sum(isinstance(m, ModelResponse) for m in messages)
        if step >= len(calls):
            return ModelResponse(parts=[TextPart("done")])
        name, args = calls[step]
        if "PLAN" in args.values():
            created = next(
                p.content
                for m in messages
                for p in m.parts
                if p.part_kind == "tool-return" and p.tool_name == "plan_create"
            )
            args = {k: created["plan_id"] if v == "PLAN" else v for k, v in args.items()}
        return ModelResponse(parts=[ToolCallPart(name, args)])

    return FunctionModel(respond)


def parts(result: Any, kind: str, tool: str) -> list[Any]:
    return [
        p
        for m in result.all_messages()
        for p in m.parts
        if p.part_kind == kind and getattr(p, "tool_name", None) == tool
    ]


async def agent_runs(tmp: Path) -> None:
    from stub_llm import _sample_op

    script = [
        ("load_capability", {"id": "tct-poc-plan"}),
        ("kb_status", {}),
        ("plan_create", {}),
        ("plan_add_ops", {"plan_id": "PLAN", "ops": [_sample_op()]}),
        ("plan_preview", {"plan_id": "PLAN"}),
        ("plan_apply", {"plan_id": "PLAN"}),
    ]
    for kind in ("accept", "decline"):
        asked: list[str] = []
        infos: list[AgentInfo] = []
        session = Session(tmp, f"agent-{kind}")
        toolset = build_toolset(session.transport, approver(kind, asked))
        async with toolset:
            result = await build_agent(scripted_model(script, infos), toolset).run("go")
        tag = f"agent skill run, elicitation {kind}"
        returns = parts(result, "tool-return", "plan_apply")
        content = str(returns[0].content) if returns else ""
        if kind == "accept":
            check(
                f"{tag}: status -> plan -> apply", "applied" in content and len(asked) == 1, content
            )
        else:
            check(
                f"{tag}: error {{code,message,hint}} reaches the model, run ends normally",
                "plan_not_approved" in content and "hint" in content and result.output == "done",
                content,
            )
            continue
        body = [
            str(p.content)
            for m in result.all_messages()
            for p in m.parts
            if type(p).__name__ == "InstructionDeltaPart"
        ]
        check(
            "skill loaded on demand: SKILL.md body added as an instruction part",
            any("Status, then plan" in text for text in body)
            and "Status, then plan" not in str(infos[0].instructions),
            body,
        )
        check(
            "skill listed to the model before loading",
            "tct-poc-plan" in str(infos[0].instructions),
            infos[0].instructions,
        )
        check(
            "server instructions in the model instructions",
            "Invariants: nothing is ever deleted" in str(infos[0].instructions),
            infos[0].instructions,
        )
        sent = {t.name for t in infos[-1].function_tools}
        check(
            "model tools = server's model-visible tools + load_capability",
            sent == MODEL_TOOLS | RUNTIME_TOOLS,
            sorted(sent),
        )
        check(
            "no shell, file, script or plan_decide tool offered",
            not [n for n in sent if FORBIDDEN.search(n)],
            sorted(sent),
        )
        params = infos[-1].model_request_parameters
        check("no provider-native tool requested", not params.native_tools, params.native_tools)
        check(
            "confirm_token is visible to the model",
            "confirm_token" in str(parts(result, "tool-return", "plan_preview")[0].content),
        )


async def hostile_calls(tmp: Path) -> None:
    """The model invents tools; none must run. app-tools=always: the server lists plan_decide."""
    names = [
        "plan_decide",
        "shell",
        "run_skill_script",
        "read_skill_resource",
        "read_file",
        "load_skill",
    ]
    for name in names:
        infos: list[AgentInfo] = []
        session = Session(tmp, f"hostile-{name}", "--app-tools", "always")
        toolset = build_toolset(session.transport, approver("accept", []))
        async with toolset:
            listed = {t.name for t in await toolset.list_tools()}
            result = await build_agent(scripted_model([(name, {})], infos), toolset).run("go")
        offered = {t.name for t in infos[0].function_tools}
        returns = parts(result, "tool-return", name)
        called = [
            e
            for e in session.events()
            if e.get("method") == "tools/call" and e.get("target") == name
        ]
        check(
            f"model call to {name!r} is rejected and never reaches the server",
            len(returns) == 1
            and f"Unknown tool name: '{name}'" in str(returns[0].content)
            and returns[0].outcome != "success"
            and not called
            and name not in offered,
            (sorted(offered), returns),
        )
    check(
        "app-tools=always: plan_decide listed by the server, filtered from the model",
        "plan_decide" in listed and "plan_decide" not in offered,
        (listed, offered),
    )


async def skill_variants(tmp: Path) -> None:
    from pydantic_ai_skills import SkillsCapability

    async def offered_with(capabilities: list[Any], calls: list[Any], name: str) -> tuple:
        infos: list[AgentInfo] = []
        toolset = build_toolset(Session(tmp, name).transport)
        async with toolset:
            agent = build_agent(scripted_model(calls, infos), toolset, capabilities)
            result = await agent.run("go")
        return {t.name for t in infos[-1].function_tools}, result

    load = [("load_capability", {"id": "tct-poc-plan"})]
    offered, result = await offered_with(core_skill_capabilities(), load, "core-skill")
    loaded = any(
        "Status, then plan" in str(getattr(p, "content", ""))
        for m in result.all_messages()
        for p in m.parts
        if type(p).__name__ == "InstructionDeltaPart"
    )
    check(
        "core Capability(defer_loading=True): skill loads, no extra tool",
        loaded and offered == MODEL_TOOLS | RUNTIME_TOOLS,
        offered,
    )

    if sys.platform == "win32":
        print("SKIP  pydantic-ai-skills checks: the library cannot start on Windows")
        return

    library = tmp / "skills-with-files" / "demo"
    (library / "scripts").mkdir(parents=True)
    (library / "references").mkdir()
    (library / "SKILL.md").write_text(
        "---\nname: demo\ndescription: Demo skill with files.\n---\nDemo.\n", "utf-8"
    )
    (library / "scripts" / "run.py").write_text("print('ran')\n", "utf-8")
    (library / "references" / "note.md").write_text("note\n", "utf-8")
    offered, _ = await offered_with([SkillsCapability(library.parent)], [], "skills-default")
    check(
        "pydantic-ai-skills DEFAULTS add run_skill_script and read_skill_resource",
        {"run_skill_script", "read_skill_resource"} <= offered,
        offered,
    )
    safe = SkillsCapability(library.parent, resources=False, scripts=False)
    offered, _ = await offered_with([safe], [], "skills-safe")
    check(
        "pydantic-ai-skills with resources=False, scripts=False: no file or script tool",
        offered == MODEL_TOOLS | RUNTIME_TOOLS,
        offered,
    )


async def test_model(tmp: Path) -> None:
    session = Session(tmp, "testmodel")
    toolset = build_toolset(session.transport)
    model = TestModel(call_tools=["kb_status", "job_status"], custom_output_text="ok")
    async with toolset:
        agent = Agent(model, toolsets=[toolset])
        try:
            result = await agent.run("go")
            called = [
                p.tool_name
                for m in result.all_messages()
                for p in m.parts
                if p.part_kind == "tool-call"
            ]
        except Exception as exc:
            called = [repr(exc)]
    offered = {t.name for t in model.last_model_request_parameters.function_tools}
    check("TestModel: bare agent offers only the server's tools", offered == MODEL_TOOLS, offered)
    check(
        "TestModel: generated calls run (job_status with a made-up id fails cleanly)",
        "kb_status" in called and "job_status" in called,
        called,
    )


async def default_error_behaviour(tmp: Path) -> None:
    """Why runtime.py sets tool_error_behavior='failed'."""
    session = Session(tmp, "default-errors")
    toolset = MCPToolset(session.transport, init_timeout=30)
    calls = [("job_status", {"job_id": "nope"})] * 3
    async with toolset:
        try:
            await Agent(scripted_model(calls, []), toolsets=[toolset]).run("go")
            outcome = "run completed"
        except Exception as exc:
            outcome = f"{type(exc).__name__}: {exc}"
    check(
        "default tool_error_behavior: repeated server errors abort the run",
        outcome.startswith("UnexpectedModelBehavior"),
        outcome,
    )


def env_check(tmp: Path) -> None:
    traces = list(tmp.glob("*.jsonl"))
    names: set[str] = set()
    for path in traces:
        first = json.loads(path.read_text("utf-8").splitlines()[0])
        names |= set(first["env_names"])
    leaked = sorted(n for n in names if re.search(r"KEY|TOKEN|SECRET|PASSWORD", n))
    check(
        f"server env ({len(traces)} processes): no key, token or secret variable",
        traces and not leaked,
        leaked,
    )
    results.append({"check": "server env names", "ok": None, "detail": " ".join(sorted(names))})


def keyring_checks(tmp: Path) -> None:
    keystore.use_temp_backend(tmp / "keyring")
    try:
        keystore.get_api_key()
        absent = False
    except LookupError:
        absent = True
    check("keyring: no key -> LookupError (no env fallback)", absent)
    keystore.set_api_key("sk-stub-from-keyring")
    check(
        "keyring: round trip through the temp backend",
        keystore.get_api_key() == "sk-stub-from-keyring"
        and (tmp / "keyring" / "python_keyring").is_dir(),
        keyring.get_keyring(),
    )
    try:
        build_model("http://127.0.0.1:1/v1", "", "gpt-5")
        refused = False
    except ValueError:
        refused = True
    check("build_model refuses an empty key", refused)


async def stub_checks(tmp: Path) -> None:
    key = keystore.get_api_key()
    cases = [
        # (name, reject policy, azure api version, streaming, expected downgrades)
        ("no rejection", "off", None, True, []),
        ("400 on the parameter", "param", None, True, [("low", "omitted")]),
        ("400 on tools+effort", "tools", None, True, [("low", "none")]),
        (
            "400 on tools, then on none",
            "always-tools",
            None,
            True,
            [("low", "none"), ("none", "omitted")],
        ),
        ("400 on tools+effort, not streamed", "tools", None, False, [("low", "none")]),
        ("Azure client", "param", "2024-10-21", True, [("low", "omitted")]),
    ]
    for name, reject, api_version, streaming, expected in cases:
        session = Session(tmp, f"stub-{len(results)}")
        toolset = build_toolset(session.transport, approver("accept", []))
        with StubLLM(reject) as stub:
            base = stub.url if api_version else f"{stub.url}/v1"
            model = build_model(base, key, "gpt-5", api_version, "low")
            async with toolset:
                agent = build_agent(model, toolset)
                if streaming:
                    out = io.StringIO()
                    seen = await stream(agent, PROMPT, out)
                    applied = "applied" in str(seen["results"].get("plan_apply"))
                    chunks = len(seen["text_chunks"])
                else:
                    result = await agent.run(PROMPT)
                    applied = "applied" in str(
                        [p.content for p in parts(result, "tool-return", "plan_apply")]
                    )
                    chunks = None
            tag = f"stub, {name}"
            check(f"{tag}: skill run applies the plan", applied)
            check(f"{tag}: downgrades {expected}", model.downgrades == expected, model.downgrades)
            # Sticky: after the last downgrade no request is refused again.
            refusals = len(expected)
            check(
                f"{tag}: {refusals} refused request(s), then none",
                len(stub.requests) == 6 + 1 + refusals,
                len(stub.requests),
            )
            check(
                f"{tag}: skill body on the wire after load_capability",
                "Status, then plan" in json.dumps(stub.requests[-1]["messages"]),
            )
            used = {r["api_key"] if api_version else r["authorization"] for r in stub.requests}
            want = key if api_version else f"Bearer {key}"
            check(
                f"{tag}: key from the keyring on every request",
                used == {want},
                "unexpected auth header",
            )
            check(
                f"{tag}: stream flag {streaming}",
                {r["stream"] for r in stub.requests} == {streaming},
            )
            if api_version:
                check(
                    f"{tag}: Azure deployment URL with api-version",
                    all(
                        "/openai/" in r["path"] and "api-version=" in r["path"]
                        for r in stub.requests
                    ),
                    stub.requests[0]["path"],
                )
            if streaming:
                check(f"{tag}: final text streamed in several chunks", chunks > 3, chunks)
                offered = set(stub.requests[-1]["tools"])
                check(
                    f"{tag}: tools on the wire = server set (+ load_capability)",
                    offered - RUNTIME_TOOLS == MODEL_TOOLS,
                    sorted(offered),
                )


async def newer_models(tmp: Path) -> None:
    """Model names Pydantic AI would refuse by itself; the endpoint must get to decide."""
    for name, effort in (
        ("gpt-5.4", None),
        ("gpt-5.6", None),
        ("gpt-5.6", "low"),
        ("gpt-6.1-sol", None),
        ("gpt-6.1-sol", "low"),
    ):
        toolset = build_toolset(
            Session(tmp, f"new-{name}-{effort}").transport, approver("accept", [])
        )
        with StubLLM("needs-none") as stub:
            model = build_model(f"{stub.url}/v1", keystore.get_api_key(), name, None, effort)
            async with toolset:
                try:
                    result = await build_agent(model, toolset).run(PROMPT)
                    outcome = str([p.content for p in parts(result, "tool-return", "plan_apply")])
                except Exception as exc:
                    outcome = f"{type(exc).__name__}: {exc}"
        check(
            f"stub, {name} effort={effort}: ladder reaches 'none' and the run applies",
            "applied" in outcome and model.downgrades == [(effort or "unset", "none")],
            (outcome, model.downgrades),
        )


async def in_process(tmp: Path) -> None:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(POC2))
    import server as poc2  # the POC-2 server module, unchanged

    asked: list[str] = []
    toolset = build_toolset(poc2.build_server("en"), approver("accept", asked))
    async with toolset:
        listed = {t.name for t in await toolset.list_tools()}
        plan_id, _ = await previewed_plan(toolset)
        ok, text = await apply(toolset, {"plan_id": plan_id})
    check(
        "in-process transport: same tools, elicitation applies the plan",
        listed == MODEL_TOOLS and ok and "elicitation" in text and len(asked) == 1,
        text,
    )


async def main() -> int:
    warnings.filterwarnings("ignore", message=".*deprecated by its provider.*")
    before = snapshot()
    with tempfile.TemporaryDirectory() as name:
        tmp = Path(name)
        os.environ["TCT_HOME"] = str(tmp)
        for sentinel in SENTINELS:
            os.environ[sentinel] = "sentinel-must-not-leak"
        keyring_checks(tmp)
        await surface(tmp, "auto")
        await surface(tmp, "legacy")
        await no_handler(tmp)
        await agent_runs(tmp)
        await hostile_calls(tmp)
        await skill_variants(tmp)
        await test_model(tmp)
        await default_error_behaviour(tmp)
        await stub_checks(tmp)
        await newer_models(tmp)
        await in_process(tmp)
        env_check(tmp)
    check(
        "real ~/.telcontar, keyring, fastmcp and telcontar dirs untouched",
        snapshot() == before,
        [k for k, v in snapshot().items() if v != before[k]],
    )

    scored = [r for r in results if r["ok"] is not None]
    failed = [r for r in scored if not r["ok"]]
    versions = {
        p: version(p)
        for p in (
            "pydantic-ai-slim",
            "pydantic-ai-skills",
            "pydantic-ai-harness",
            "fastmcp-slim",
            "mcp",
            "openai",
            "keyring",
            "keyrings.alt",
        )
    }
    cache = HERE / ".cache"
    cache.mkdir(exist_ok=True)
    (cache / "checks.json").write_text(
        json.dumps({"versions": versions, "python": sys.version, "results": results}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print(f"\n{len(scored) - len(failed)}/{len(scored)} checks pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
