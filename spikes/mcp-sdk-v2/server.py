"""POC-2: a minimal telcontar-like server on the MCP Python SDK v2 (throwaway).

Nothing here touches user files: plans are simulated on the synthetic fixtures.
Note: no `from __future__ import annotations` — the SDK evaluates tool annotations,
and some refer to names local to build_server().
"""

import argparse
import asyncio
import copy
import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Annotated, Any, Literal

import planlib
from mcp.server.apps import Apps, client_supports_apps
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.resolve import Elicit, ElicitationResult, Resolve
from mcp_types import (
    CallToolResult,
    EmptyResult,
    SubscribeRequestParams,
    TextContent,
    ToolAnnotations,
    UnsubscribeRequestParams,
)
from pydantic import BaseModel, Field
from strings import APPROVAL_QUESTION, INSTRUCTIONS, PROMPT_CHECK

HERE = Path(__file__).parent
STATUS_URI = "tct://kb/status"
VIEW_URI = "ui://tct/plan"
PLACEHOLDER_VIEW = (
    "<!doctype html><meta charset='utf-8'><title>tct plan</title>"
    "<p>POC placeholder view. Pass --view-html to replace it.</p>"
)


# --- output schemas ---------------------------------------------------------------------


class DocumentCounts(BaseModel):
    total: int
    new: int
    modified: int
    moved: int
    missing: int


class KbStatus(BaseModel):
    kb: str
    root: str
    profile: str
    lang: str
    documents: DocumentCounts
    folders: list[str]
    jobs_running: int
    plans_pending: int
    last_scan: str | None


class JobStarted(BaseModel):
    job_id: str
    state: str


class JobStatus(BaseModel):
    job_id: str
    state: Literal["running", "done", "cancelled"]
    progress: float


class PlanRef(BaseModel):
    plan_id: str
    kb: str
    state: str
    ops: int


class Summary(BaseModel):
    ops: int
    by_op: dict[str, int]
    deviations: int
    below_threshold: int


class PlanOp(BaseModel):
    op_id: str
    op: str
    doc_id: str
    path: str
    dest_dir: str | None = None
    new_name: str | None = None
    reason: str
    new_path: str | None
    conformance: str
    confidence: float


class Checks(BaseModel):
    collisions: list[str]
    long_paths: list[str]
    emptied_dirs: list[str]
    flagged_docs: list[str]


class Trees(BaseModel):
    before: dict[str, Any]
    after: dict[str, Any]


class Plan(BaseModel):
    plan_id: str
    kb: str
    state: str
    approval_mode: str
    confirm_token: str
    summary: Summary
    ops: list[PlanOp]
    checks: Checks
    tree: Trees


class ApplyResult(BaseModel):
    plan_id: str
    state: str
    applied: int
    approved_by: Literal["elicitation", "app", "two_step"]
    note: str = ""


class Decision(BaseModel):
    plan_id: str
    state: str
    excluded_op_ids: list[str]


class NewOp(BaseModel):
    op: Literal["move", "rename", "trash"]
    path: str
    doc_id: str = ""
    dest_dir: str | None = None
    new_name: str | None = None
    reason: str = ""
    confidence: float = Field(default=1.0, ge=0, le=1)


class Approval(BaseModel):
    """Flat form schema, as clients render it."""

    approve: bool = Field(title="Approve", description="Apply the plan")
    note: str = Field(default="", title="Note", description="Optional comment")


# --- helpers ----------------------------------------------------------------------------


def ok(model: BaseModel, text: str) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=model.model_dump(mode="json"),
    )


def fail(code: str, message: str, hint: str) -> CallToolResult:
    """Structured error. The client does not validate it against the output schema."""
    error = {"code": code, "message": message, "hint": hint}
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(error, ensure_ascii=False))],
        structured_content=error,
        is_error=True,
    )


def annotations(read_only: bool, destructive: bool = False, idempotent: bool = False):
    return ToolAnnotations(
        read_only_hint=read_only,
        destructive_hint=destructive,
        idempotent_hint=idempotent,
        open_world_hint=False,
    )


def supports_form(capabilities: Any) -> bool:
    """A bare `elicitation: {}` means form support; url-only does not."""
    elicitation = capabilities.elicitation if capabilities else None
    return elicitation is not None and (elicitation.form is not None or elicitation.url is None)


# --- server -----------------------------------------------------------------------------


def build_server(
    lang: str = "en",
    view_html: str | None = None,
    trace_path: Path | None = None,
    app_tools: str = "auto",
    job_step_seconds: float = 0.2,
) -> MCPServer:
    status = json.loads((HERE / "fixtures" / "status.json").read_text(encoding="utf-8"))
    status["lang"] = lang
    fixture = json.loads((HERE / "fixtures" / "plan.json").read_text(encoding="utf-8"))
    base_files = planlib.tree_files(fixture["tree"]["before"])
    # The confirm token only exists once a preview has been served.
    plans: dict[str, dict[str, Any]] = {fixture["plan_id"]: fixture | {"confirm_token": ""}}
    excluded: dict[str, list[str]] = {}
    jobs: dict[str, dict[str, Any]] = {}
    tasks: set[asyncio.Task] = set()
    legacy_subscribers: dict[int, Any] = {}

    def trace(event: str, **data: Any) -> None:
        if trace_path is None:
            return
        line = json.dumps({"t": round(time.time(), 3), "event": event, **data}, default=str)
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        with trace_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    trace("start", lang=lang, env_names=sorted(os.environ))

    def app_tools_visible(ctx: Any) -> bool:
        return app_tools == "always" or (app_tools == "auto" and client_supports_apps(ctx))

    async def middleware(ctx, call_next):
        info = ctx.session.client_params.client_info if ctx.session.client_params else None
        caps = ctx.session.client_capabilities
        trace(
            "request",
            method=ctx.method,
            protocol_version=ctx.protocol_version,
            client=f"{info.name} {info.version}" if info else None,
            capabilities=caps.model_dump(mode="json", exclude_none=True) if caps else None,
            target=(ctx.params or {}).get("name") or (ctx.params or {}).get("uri"),
        )
        result = await call_next(ctx)
        if ctx.method == "tools/list" and not app_tools_visible(ctx):
            # `_meta.ui.visibility` is only a host-side hint: hide the tool ourselves.
            if isinstance(result, dict):
                result["tools"] = [t for t in result["tools"] if t["name"] != "plan_decide"]
            else:
                result.tools = [t for t in result.tools if t.name != "plan_decide"]
        return result

    apps = Apps()
    html = Path(view_html).read_text(encoding="utf-8") if view_html else PLACEHOLDER_VIEW
    apps.add_html_resource(VIEW_URI, html, name="plan-review", title="Plan review")

    def check_kb(kb: str | None) -> CallToolResult | None:
        if kb in (None, status["kb"], status["root"]):
            return None
        return fail("kb_not_found", f"Unknown base: {kb}", f"Use kb='{status['kb']}'.")

    def missing_plan(plan_id: str) -> CallToolResult:
        return fail("plan_not_found", f"Unknown plan: {plan_id}", "Call plan_create first.")

    @apps.tool(
        resource_uri=VIEW_URI,
        title="Preview plan",
        description="Before/after diff and checks of a plan.",
        annotations=annotations(read_only=True, idempotent=True),
    )
    def plan_preview(plan_id: str, kb: str | None = None) -> Annotated[CallToolResult, Plan]:
        if error := check_kb(kb):
            return error
        if (plan := plans.get(plan_id)) is None:
            return missing_plan(plan_id)
        if plan["state"] == "draft":
            plan["state"] = "previewed"
        plan["confirm_token"] = plan["confirm_token"] or secrets.token_hex(8)
        summary = plan["summary"]
        return ok(
            Plan(**plan),
            f"Plan {plan_id} ({plan['state']}): {summary['ops']} ops, "
            f"{summary['deviations']} deviation(s), {summary['below_threshold']} below threshold.",
        )

    @apps.tool(
        resource_uri=VIEW_URI,
        visibility=["app"],
        title="Decide on plan",
        description="Record the user's decision taken in the review view. Not for the model.",
        annotations=annotations(read_only=False, idempotent=True),
    )
    def plan_decide(
        ctx: Context,
        plan_id: str,
        decision: Literal["approve", "reject"],
        confirm_token: str,
        excluded_op_ids: list[str] | None = None,
    ) -> Annotated[CallToolResult, Decision]:
        if not app_tools_visible(ctx):
            return fail("not_supported", "plan_decide is for the review view.", "Use plan_apply.")
        if (plan := plans.get(plan_id)) is None:
            return missing_plan(plan_id)
        if plan["state"] not in ("previewed", "approved", "rejected"):
            return fail("plan_not_approved", f"Plan is {plan['state']}.", "Preview it first.")
        if not secrets.compare_digest(confirm_token, plan["confirm_token"]):
            return fail("approval_required", "Wrong confirm_token.", "Call plan_preview again.")
        plan["state"] = "approved" if decision == "approve" else "rejected"
        excluded[plan_id] = excluded_op_ids or []
        trace("decision", path="app", decision=decision)
        return ok(
            Decision(plan_id=plan_id, state=plan["state"], excluded_op_ids=excluded[plan_id]),
            f"Plan {plan_id} {plan['state']}.",
        )

    mcp = MCPServer(
        "tct-poc",
        title="telcontar POC",
        version="0.0.0",
        instructions=INSTRUCTIONS[lang],
        extensions=[apps],
        middleware=[middleware],
        log_level="WARNING",
    )

    # --- resources and subscriptions

    def status_now() -> KbStatus:
        status["jobs_running"] = sum(j["state"] == "running" for j in jobs.values())
        status["plans_pending"] = sum(
            p["state"] in ("draft", "previewed", "approved") for p in plans.values()
        )
        return KbStatus(**status)

    @mcp.resource(STATUS_URI, name="kb-status", title="Status", mime_type="application/json")
    def kb_status_resource() -> str:
        return status_now().model_dump_json()

    # MCPServer serves 2026-07-28 `subscriptions/listen` itself, but has no public hook for the
    # handshake-era `resources/subscribe`: register on the private low-level server.
    async def on_subscribe(ctx, params: SubscribeRequestParams) -> EmptyResult:
        if str(params.uri) == STATUS_URI:
            legacy_subscribers[id(ctx.session._connection)] = ctx.session
        return EmptyResult()

    async def on_unsubscribe(ctx, params: UnsubscribeRequestParams) -> EmptyResult:
        legacy_subscribers.pop(id(ctx.session._connection), None)
        return EmptyResult()

    low = mcp._lowlevel_server
    low.add_request_handler("resources/subscribe", SubscribeRequestParams, on_subscribe)
    low.add_request_handler("resources/unsubscribe", UnsubscribeRequestParams, on_unsubscribe)

    async def notify_status(ctx: Context) -> None:
        await ctx.notify_resource_updated(STATUS_URI)  # 2026-07-28 listen streams
        for key, session in list(legacy_subscribers.items()):  # handshake-era subscribers
            try:
                await session.send_resource_updated(STATUS_URI)
            except Exception as exc:  # a gone client must not break the job
                print(f"dropping subscriber: {exc!r}", file=sys.stderr)
                legacy_subscribers.pop(key, None)

    # --- status and jobs

    @mcp.tool(title="Base status", annotations=annotations(read_only=True, idempotent=True))
    def kb_status(kb: str | None = None) -> Annotated[CallToolResult, KbStatus]:
        """Git-like state of the knowledge base."""
        if error := check_kb(kb):
            return error
        current = status_now()
        text = f"{current.documents.total} documents, {current.documents.new} new."
        return ok(current, text)

    async def run_scan(job_id: str, ctx: Context) -> None:
        job = jobs[job_id]
        for step in range(1, 6):
            await asyncio.sleep(job_step_seconds)
            job["progress"] = step / 5
        job["state"] = "done"
        status["last_scan"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        await notify_status(ctx)

    @mcp.tool(title="Scan base", annotations=annotations(read_only=False, idempotent=True))
    async def kb_scan(ctx: Context, kb: str | None = None) -> Annotated[CallToolResult, JobStarted]:
        """Refresh the inventory. Returns a job_id at once; poll job_status."""
        if error := check_kb(kb):
            return error
        job_id = f"job-{secrets.token_hex(4)}"
        jobs[job_id] = {"job_id": job_id, "state": "running", "progress": 0.0}
        task = asyncio.create_task(run_scan(job_id, ctx))
        jobs[job_id]["task"] = task
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return ok(JobStarted(job_id=job_id, state="running"), f"Scan started: {job_id}.")

    def job_view(job: dict[str, Any]) -> JobStatus:
        return JobStatus(job_id=job["job_id"], state=job["state"], progress=job["progress"])

    @mcp.tool(title="Job status", annotations=annotations(read_only=True, idempotent=True))
    def job_status(job_id: str) -> Annotated[CallToolResult, JobStatus]:
        """State and progress of a job."""
        if (job := jobs.get(job_id)) is None:
            return fail("job_not_found", f"Unknown job: {job_id}", "Use the id from kb_scan.")
        return ok(job_view(job), f"{job_id}: {job['state']} {job['progress']:.0%}.")

    @mcp.tool(title="Cancel job", annotations=annotations(read_only=False, idempotent=True))
    async def job_cancel(job_id: str, ctx: Context) -> Annotated[CallToolResult, JobStatus]:
        """Cancel a running job. A finished job is left as it is."""
        if (job := jobs.get(job_id)) is None:
            return fail("job_not_found", f"Unknown job: {job_id}", "Use the id from kb_scan.")
        if job["state"] == "running":
            job["task"].cancel()
            job["state"] = "cancelled"
            await notify_status(ctx)
        return ok(job_view(job), f"{job_id}: {job['state']}.")

    # --- plans

    def recompute(plan: dict[str, Any]) -> None:
        plan |= planlib.derive(status["kb"], base_files, plan["ops"], ["doc-005"])
        plan["state"], plan["confirm_token"] = "draft", ""  # a changed plan needs a new preview
        excluded.pop(plan["plan_id"], None)

    def ref(plan: dict[str, Any]) -> CallToolResult:
        model = PlanRef(
            plan_id=plan["plan_id"], kb=plan["kb"], state=plan["state"], ops=len(plan["ops"])
        )
        return ok(model, f"Plan {model.plan_id}: {model.state}, {model.ops} ops.")

    @mcp.tool(title="Create plan", annotations=annotations(read_only=False))
    def plan_create(kb: str | None = None) -> Annotated[CallToolResult, PlanRef]:
        """Open an empty operation plan."""
        if error := check_kb(kb):
            return error
        plan_id = f"plan-{secrets.token_hex(4)}"
        plan = {"plan_id": plan_id, "kb": status["kb"], "approval_mode": "always", "ops": []}
        recompute(plan)
        plans[plan_id] = plan
        return ref(plan)

    @mcp.tool(title="Add operations", annotations=annotations(read_only=False))
    def plan_add_ops(plan_id: str, ops: list[NewOp]) -> Annotated[CallToolResult, PlanRef]:
        """Add typed operations (move, rename, trash) to a plan that is not applied."""
        if (plan := plans.get(plan_id)) is None:
            return missing_plan(plan_id)
        if plan["state"] == "applied":
            return fail("plan_already_applied", "Plan was applied.", "Create a new plan.")
        added = []
        for number, new in enumerate(ops, start=len(plan["ops"]) + 1):
            for value in (new.path, new.dest_dir, new.new_name):
                if value and (value.startswith(("/", "\\")) or ".." in Path(value).parts):
                    return fail("path_outside_base", f"Refused path: {value}", "Use base paths.")
            if new.path not in base_files:
                return fail("path_outside_base", f"Not in the base: {new.path}", "See kb_status.")
            needed = {"move": new.dest_dir, "rename": new.new_name, "trash": new.reason}[new.op]
            if not needed:
                return fail("profile_validation", f"{new.op} misses a field.", "See the schema.")
            low_conf = new.confidence < planlib.THRESHOLDS.get(new.op, 0.0)
            added.append(
                new.model_dump(exclude_none=True)
                | {
                    "op_id": f"op-{number}",
                    "doc_id": new.doc_id or f"doc-{number:03d}",
                    "conformance": "below_threshold" if low_conf else "conforms",
                }
            )
        plan = plans[plan_id] = copy.deepcopy(plan)
        plan["ops"] += added
        recompute(plan)
        return ref(plan)

    def ask_approval(plan_id: str, ctx: Context) -> Approval | Elicit[Approval] | None:
        """Ask only when the plan is previewed and the client can show a form."""
        plan = plans.get(plan_id)
        if plan is None or plan["state"] != "previewed":
            return None
        if not supports_form(ctx.client_capabilities):
            return None
        summary = plan["summary"]
        trace("elicitation", path="form", protocol_version=ctx.protocol_version)
        question = APPROVAL_QUESTION[lang].format(
            plan_id=plan_id,
            ops=summary["ops"],
            deviations=summary["deviations"],
            low=summary["below_threshold"],
        )
        return Elicit(question, Approval)

    @mcp.tool(
        title="Apply plan",
        annotations=annotations(read_only=False, destructive=True, idempotent=True),
    )
    async def plan_apply(
        ctx: Context,
        plan_id: str,
        approval: Annotated[ElicitationResult[Approval], Resolve(ask_approval)],
        confirm_token: str | None = None,
    ) -> Annotated[CallToolResult, ApplyResult]:
        """Execute a previewed plan after the user's approval (simulated in this POC)."""
        if (plan := plans.get(plan_id)) is None:
            return missing_plan(plan_id)
        state = plan["state"]
        if state == "applied":
            return ok(ApplyResult(**plan["result"]), f"Plan {plan_id} was already applied.")
        if state == "draft":
            return fail("plan_not_approved", "Plan not previewed.", "Call plan_preview first.")
        if state == "rejected":
            return fail("plan_not_approved", "The user rejected the plan.", "Do not retry.")
        note = ""
        if state == "approved":
            by = "app"
        elif supports_form(ctx.client_capabilities):
            action = approval.action
            answer = getattr(approval, "data", None)
            trace("elicitation_answer", action=action, approve=getattr(answer, "approve", None))
            if action != "accept" or answer is None or not answer.approve:
                return fail(
                    "plan_not_approved",
                    f"Approval {'refused' if action == 'accept' else action}. Plan stays pending.",
                    "Do not retry unless the user asks.",
                )
            by, note = "elicitation", answer.note
        else:
            trace("elicitation", path="two_step", protocol_version=ctx.protocol_version)
            if not confirm_token or not secrets.compare_digest(
                confirm_token, plan["confirm_token"]
            ):
                return fail(
                    "approval_required",
                    "This client cannot show an approval form.",
                    "Pass the confirm_token returned by plan_preview.",
                )
            by = "two_step"
        applied = len([o for o in plan["ops"] if o["op_id"] not in excluded.get(plan_id, [])])
        plan["state"] = "applied"
        plan["result"] = {
            "plan_id": plan_id,
            "state": "applied",
            "applied": applied,
            "approved_by": by,
            "note": note,
        }
        await notify_status(ctx)
        return ok(ApplyResult(**plan["result"]), f"Plan {plan_id} applied: {applied} ops.")

    # --- prompt

    text = PROMPT_CHECK[lang]

    @mcp.prompt(name="check", title=text["title"], description=text["description"])
    def check(instructions: str = "") -> str:
        message = f"{text['body']}\n\n{text['status']}: {status_now().model_dump_json()}"
        if instructions:
            message += f"\n\n{text['extra']}: {instructions}"
        return message

    return mcp


def http_app(mcp: MCPServer):
    """Streamable HTTP app on loopback, with CORS for a browser host on localhost."""
    from starlette.middleware.cors import CORSMiddleware

    return CORSMiddleware(
        mcp.streamable_http_app(),
        allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id", "Mcp-Protocol-Version"],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port on 127.0.0.1")
    parser.add_argument("--lang", choices=sorted(INSTRUCTIONS), default="en")
    parser.add_argument("--view-html", default=os.environ.get("TCT_POC_VIEW_HTML"))
    parser.add_argument("--trace", type=Path, help="append a JSONL trace to this file")
    parser.add_argument(
        "--app-tools",
        choices=["auto", "always", "never"],
        default="auto",
        help="expose plan_decide: only to MCP Apps clients (auto), to all, or to none",
    )
    args = parser.parse_args()
    mcp = build_server(args.lang, args.view_html, args.trace, args.app_tools)
    if args.transport == "stdio":
        mcp.run("stdio")
    else:
        import uvicorn

        uvicorn.run(http_app(mcp), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
