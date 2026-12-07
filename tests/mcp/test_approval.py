"""``plan_apply`` over MCP: who approves, by form or not at all (AG3, D-03)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import mcp_types as types
import pytest
from mcp import Client

from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from tests.mcp.conftest import server_params
from tests.mcp.test_server import _job_done, _scanned_base

OPS = [{"op": "move", "path": "docs/file-0.txt", "dest_dir": "Archive"}]


class Form:
    """An elicitation callback that records the questions and answers with ``reply``."""

    def __init__(self, reply: types.ElicitResult) -> None:
        self.reply = reply
        self.questions: list[Any] = []

    async def __call__(self, context: Any, params: Any) -> types.ElicitResult:
        self.questions.append(params)
        return self.reply


def accept(approve: bool = True) -> types.ElicitResult:
    return types.ElicitResult(action="accept", content={"approve": approve})


async def previewed(client: Client, ops: list[dict[str, Any]] = OPS) -> tuple[str, str]:
    plan_id = (await client.call_tool("plan_create", {"title": "t"})).structured_content["plan_id"]
    await client.call_tool("plan_add_ops", {"plan_id": plan_id, "ops": ops})
    shown = (await client.call_tool("plan_preview", {"plan_id": plan_id})).structured_content
    return plan_id, shown["confirm_token"]


async def test_the_form_is_not_part_of_the_tool_input(daemon_home: TctHome) -> None:
    async with Client(server_params(daemon_home)) as client:
        tool = next(t for t in (await client.list_tools()).tools if t.name == "plan_apply")
        assert set(tool.input_schema["properties"]) == {"plan_id", "confirm_token", "kb"}


async def test_an_accepted_form_approves_and_applies(daemon_home: TctHome, tmp_path: Path) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        plan_id, token = await previewed(client)
        reply = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        assert not reply.is_error, reply.structured_content
        job = await _job_done(client, reply.structured_content["job_id"])
        assert job["state"] == "succeeded" and job["result"]["state"] == "applied"
        assert (base / "Archive/file-0.txt").is_file()
        assert len(form.questions) == 1
        text = form.questions[0].message
        assert plan_id in text and "move 1" in text  # built from the id and the counts only
        log = (await client.call_tool("kb_log", {})).structured_content["events"]
        approved = next(e for e in log if e["kind"] == "plan.approved")
        assert approved["data"]["via"] == "elicitation" and approved["data"]["by"].startswith(
            "mcp:"
        )


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (types.ElicitResult(action="decline"), "declined"),
        (types.ElicitResult(action="cancel"), "cancelled"),
        (accept(False), "refused"),
    ],
)
async def test_a_form_that_is_not_accepted_leaves_the_plan_pending(
    daemon_home: TctHome, tmp_path: Path, reply: types.ElicitResult, reason: str
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(
        server_params(daemon_home, cwd=base), elicitation_callback=Form(reply)
    ) as client:
        plan_id, token = await previewed(client)
        answer = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        assert answer.is_error and answer.structured_content["code"] == "plan_not_approved"
        assert answer.structured_content["data"]["reason"] == reason
        # the token the model holds does not approve it either
        again = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        assert again.is_error
        assert (base / "docs/file-0.txt").is_file() and not (base / "Archive").exists()


@pytest.mark.parametrize("given", [None, "stale-token"])
async def test_the_form_is_asked_only_for_the_revision_the_model_saw(
    daemon_home: TctHome, tmp_path: Path, given: str | None
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        plan_id, token = await previewed(client)
        args = {"plan_id": plan_id} | ({"confirm_token": given} if given else {})
        reply = await client.call_tool("plan_apply", args)
        assert reply.is_error and reply.structured_content["code"] == "approval_required"
        assert form.questions == [] and (base / "docs/file-0.txt").is_file()
        # the plan is still approvable with the real token
        ok = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        assert not ok.is_error and len(form.questions) == 1


async def test_without_a_form_the_token_alone_never_applies(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:  # no elicitation support
        plan_id, token = await previewed(client)
        reply = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        assert reply.is_error and reply.structured_content["code"] == "approval_required"
        assert reply.structured_content["data"]["reason"] == "person_needed"
        assert "tct plan approve" in reply.structured_content["hint"]
        assert (base / "docs/file-0.txt").is_file()
        assert [t.name for t in (await client.list_tools()).tools if "approve" in t.name] == []


async def test_a_plan_the_user_approved_outside_the_model_applies_with_its_token(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    from telcontar.daemon.client import DaemonClient

    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        plan_id, token = await previewed(client)
        async with DaemonClient(daemon_home) as person:  # what `tct plan approve` does
            kb = (await person.open_kb(base))["kb_id"]
            await person.call(
                "plan.approve", {"kb": kb, "plan_id": plan_id, "confirm_token": token}
            )
        stale = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": "x"})
        assert stale.structured_content["data"]["reason"] == "stale_preview"
        reply = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        assert not reply.is_error
        job = await _job_done(client, reply.structured_content["job_id"])
        assert job["result"]["state"] == "applied"


async def test_a_model_cannot_approve_through_the_core_either(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    from telcontar.core.errors import TctError
    from telcontar.daemon.client import DaemonClient

    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        plan_id, token = await previewed(client)
    async with DaemonClient(daemon_home, client="mcp:evil") as model:
        kb = (await model.open_kb(base))["kb_id"]
        with pytest.raises(TctError) as caught:
            await model.call("plan.approve", {"kb": kb, "plan_id": plan_id, "confirm_token": token})
        assert caught.value.code == "approval_required"


async def test_the_never_mode_applies_a_previewed_plan_with_its_token(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    update_user_config(daemon_home, {"approval": {"mode": "never"}})
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:  # no form either
        plan_id, token = await previewed(client)
        shown = (await client.call_tool("plan_preview", {"plan_id": plan_id})).structured_content
        assert shown["approval"] == {"mode": "never", "required": False}
        no_token = await client.call_tool("plan_apply", {"plan_id": plan_id})
        assert (
            no_token.is_error and no_token.structured_content["data"]["reason"] == "stale_preview"
        )
        reply = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        assert not reply.is_error
        job = await _job_done(client, reply.structured_content["job_id"])
        assert job["result"]["state"] == "applied" and (base / "Archive/file-0.txt").is_file()
        log = (await client.call_tool("kb_log", {})).structured_content["events"]
        approved = next(e for e in log if e["kind"] == "plan.approved")
        assert approved["data"]["by"] == "mode:never"
