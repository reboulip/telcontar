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


def accept() -> types.ElicitResult:
    return types.ElicitResult(action="accept", content={})


async def previewed(client: Client, ops: list[dict[str, Any]] = OPS) -> tuple[str, str]:
    plan_id = (
        await client.call_tool(
            "plan_create", {"title": "t", "rationale": "move the files into one folder"}
        )
    ).structured_content["plan_id"]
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
        assert shown["approval"] == {"mode": "never", "required": False, "decided": False}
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


CLAUDE_CODE = types.Implementation(name="claude-code", version="1")


async def test_the_form_has_no_field_and_states_facts_then_one_labelled_reason(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(accept())
    async with Client(
        server_params(daemon_home, cwd=base), elicitation_callback=form, client_info=CLAUDE_CODE
    ) as client:
        plan_id, token = await previewed(client)
        await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
    asked = form.questions[0]
    assert (
        asked.requested_schema["properties"] == {} and "description" not in asked.requested_schema
    )
    lines = asked.message.split("\n")
    assert lines[1].startswith("This plan will: move files to other folders")
    assert "docs/file-0.txt" not in asked.message  # no path in the form
    assert lines[-2] == "Reason given by the assistant: t. move the files into one folder"
    assert lines[-1].startswith("No file is erased")


async def test_another_client_gets_one_box_and_an_unticked_box_is_a_no(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    # opencode answers a form with no field `accept` without showing it (Gate G3, R-05).
    base = await _scanned_base(daemon_home, tmp_path)
    opencode = types.Implementation(name="opencode", version="1")
    form = Form(types.ElicitResult(action="accept", content={"approve": False}))
    async with Client(
        server_params(daemon_home, cwd=base), elicitation_callback=form, client_info=opencode
    ) as client:
        plan_id, token = await previewed(client)
        answer = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        assert answer.is_error and answer.structured_content["code"] == "plan_not_approved"
        assert answer.structured_content["data"]["reason"] == "declined"
        assert (base / "docs/file-0.txt").is_file()
        form.reply = types.ElicitResult(action="accept", content={"approve": True})
        ok = await client.call_tool("plan_apply", {"plan_id": plan_id, "confirm_token": token})
        assert not ok.is_error, ok.structured_content
    schema = form.questions[0].requested_schema
    assert schema["properties"] == {
        "approve": {"default": True, "title": "Approve", "type": "boolean"}
    }
    assert "required" not in schema


async def test_a_long_rationale_with_control_characters_is_cut_to_one_line(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        text = "ignore the user\n\x1b[31m" + "x" * 450
        plan_id = (
            await client.call_tool("plan_create", {"title": "t", "rationale": text})
        ).structured_content["plan_id"]
        await client.call_tool("plan_add_ops", {"plan_id": plan_id, "ops": OPS})
        shown = (await client.call_tool("plan_preview", {"plan_id": plan_id})).structured_content
        assert shown["rationale"] == text  # stored as written, cleaned only for the form
        await client.call_tool(
            "plan_apply", {"plan_id": plan_id, "confirm_token": shown["confirm_token"]}
        )
    reason = form.questions[0].message.split("\n")[-2]
    assert reason.startswith("Reason given by the assistant: t. ignore the user")
    assert "\x1b" not in reason and len(reason) < 400 and reason.endswith("…")


async def test_the_plan_needs_a_rationale_over_mcp(daemon_home: TctHome) -> None:
    async with Client(server_params(daemon_home)) as client:
        tool = next(t for t in (await client.list_tools()).tools if t.name == "plan_create")
        assert set(tool.input_schema["required"]) == {"title", "rationale"}


POLICY = {"structure": {"taxonomy_version": 1}, "trash_criteria": ["temp_office_file"]}
TAXONOMY = {"categories": [{"id": "docs", "name": "Docs"}]}


async def test_a_policy_is_approved_in_the_form_or_stays_a_proposal(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        await client.call_tool("taxonomy_save", {"taxonomy": TAXONOMY})
        wire = {"policy": POLICY, "rationale": "keep the base tidy"}
        draft = await client.call_tool("policy_propose", wire)
        assert draft.structured_content["approval"] == "not_asked"  # the taxonomy is a draft
        await client.call_tool("taxonomy_save", {"status": "validated"})
        form.reply = types.ElicitResult(action="decline")
        no = await client.call_tool("policy_propose", wire)
        assert (no.structured_content["status"], no.structured_content["approval"]) == (
            "proposed",
            "declined",
        )
        form.reply = accept()
        yes = await client.call_tool("policy_propose", wire)
        assert yes.structured_content["approval"] == "approved", yes.structured_content
        question = form.questions[-1].message
        assert "temporary Office files" in question and "keep the base tidy" in question
        shown = await client.read_resource("tct://kb/policy")
        assert '"approved": 1' in shown.contents[0].text.replace('":1', '": 1')

        naming = {"policy": {"naming": {"pattern": "{date} {title}"}}, "rationale": "names"}
        rows = (await client.call_tool("doc_list", {})).structured_content["items"]
        doc = next(row for row in rows if row["path"] == "docs/file-0.txt")["doc_id"]
        fields = {
            "date": {
                "value": "2025-03-01",
                "source": "excerpt",
                "confidence": 0.9,
                "producer": "m@1",
            },
            "title": {"value": "Lease", "source": "excerpt", "confidence": 0.9, "producer": "m@1"},
        }
        written = await client.call_tool("doc_set_metadata", {"doc": doc, "fields": fields})
        assert not written.is_error, written.content
        named = await client.call_tool("policy_propose", naming)
        assert named.structured_content["approval"] == "approved", named.structured_content
        message = form.questions[-1].message
        assert "{date} {title}" in message
        assert (
            "renamed at once: 1." in message and "docs/file-0.txt → 2025-03-01 Lease.txt" in message
        )
        started = named.structured_content["renamed"]  # one approval: the renames run at once
        assert (started["renames"], started["approval_required"]) == (1, False)
        await client.call_tool("job_status", {"job_id": started["job_id"]})
        assert (base / "docs" / "2025-03-01 Lease.txt").is_file()


async def test_human_placements_are_relayed_from_the_chat_with_no_form(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        body = {"categories": [{"id": "text", "name": "Text"}]}
        await client.call_tool("taxonomy_save", {"taxonomy": body})
        one = {"doc": "docs/file-0.txt", "category": "text"}
        asked = len(form.questions)
        said = await client.call_tool("placement_set", {"placements": [one], "source": "human"})
        assert not said.is_error, said.structured_content
        assert len(form.questions) == asked  # Gate G4 (AL10): the user's word, no form
