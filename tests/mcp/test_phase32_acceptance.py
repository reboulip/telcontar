"""Phase 32 acceptance (ROADMAP AG7): the duplicate-cleanup journey on ``sirh`` S, driven by the
scripted runtime against a real ``tct mcp`` and a real daemon, then ``tct undo`` from a terminal.

Cases: the form is accepted; declined; cancelled; refused; there is no form (the plan stays
pending until a person approves it outside the model); the client is unattended (same as no form).
Apply then undo gives back every byte of every file, and the surface never offers a way to delete.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import random
import subprocess
import sys
from pathlib import Path

import mcp_types as types
import pytest
from mcp import Client

from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from telcontar.daemon.client import DaemonClient
from tests.mcp.conftest import server_params
from tests.mcp.test_approval import Form, accept
from tests.support.corpora import copy_corpus
from tests.support.scripted_runtime import ScriptedRuntime


def snapshot(base: Path) -> dict[str, str]:
    """``{relative path: sha256}`` of every document (the ``.tct`` folder is not a document)."""
    return {
        p.relative_to(base).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(base.rglob("*"))
        if p.is_file() and ".tct" not in p.relative_to(base).parts
    }


@pytest.fixture
async def sirh(daemon_home: TctHome, tmp_path: Path) -> Path:
    update_user_config(daemon_home, {"daemon": {"watch": False}})  # no scan behind our back
    base = tmp_path / "sirh"
    copy_corpus(ensure_corpus("sirh", "S"), base)
    async with DaemonClient(daemon_home) as daemon:
        await daemon.call("kb.init", {"path": str(base)})
        kb = (await daemon.open_kb(base))["kb_id"]
        await daemon.job_wait((await daemon.call("kb.scan", {"kb": kb}))["job_id"], 120)
    return base


def tct(home: TctHome, base: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """A real ``tct`` process (the terminal), over the same daemon."""
    env = {k: v for k, v in os.environ.items() if k != "TCT_IN_PROCESS"}
    env["TCT_HOME"] = str(home.root)
    return subprocess.run(
        [sys.executable, "-m", "telcontar", *args, "--kb", str(base)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


async def test_accepted_form_applies_then_undo_restores_every_byte(
    daemon_home: TctHome, sirh: Path
) -> None:
    before = snapshot(sirh)
    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=sirh), elicitation_callback=form) as client:
        runtime = ScriptedRuntime(client)
        journey = await runtime.prepare()
        assert journey.groups and journey.copies, "sirh S must hold exact duplicates"
        assert journey.preview["ok"] is True
        await runtime.apply(journey)
        assert journey.job is not None and journey.job["result"]["state"] == "applied"
    assert len(form.questions) == 1 and journey.plan_id in form.questions[0].message
    after = snapshot(sirh)
    for group in journey.groups:  # the canonical copy stays, every other copy is gone
        assert group["canonical"]["path"] in after
        assert all(c["path"] not in after for c in group["copies"])
    assert set(after) == set(before) - {c["path"] for c in journey.copies}
    assert (sirh / ".tct" / "bin").is_dir()  # in the trash, not deleted
    done = tct(daemon_home, sirh, "undo")
    assert done.returncode == 0, done.stdout + done.stderr
    assert snapshot(sirh) == before


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (types.ElicitResult(action="decline"), "declined"),
        (types.ElicitResult(action="cancel"), "cancelled"),
        (accept(False), "refused"),
    ],
)
async def test_a_form_that_is_not_accepted_changes_nothing(
    daemon_home: TctHome, sirh: Path, reply: types.ElicitResult, reason: str
) -> None:
    before = snapshot(sirh)
    async with Client(
        server_params(daemon_home, cwd=sirh), elicitation_callback=Form(reply)
    ) as client:
        runtime = ScriptedRuntime(client)
        journey = await runtime.prepare()
        await runtime.apply(journey)
        assert (
            journey.apply.is_error
            and journey.apply.structured_content["code"] == "plan_not_approved"
        )
        assert journey.apply.structured_content["data"]["reason"] == reason
        await runtime.apply(journey, with_token=True)  # the token the model holds never approves
        assert journey.apply.is_error
    assert snapshot(sirh) == before


async def test_without_a_form_or_when_unattended_the_plan_waits_for_a_person(
    daemon_home: TctHome, sirh: Path
) -> None:
    before = snapshot(sirh)
    async with Client(server_params(daemon_home, cwd=sirh)) as client:  # no elicitation at all
        runtime = ScriptedRuntime(client)
        journey = await runtime.prepare()
        await runtime.apply(journey, with_token=True)
        error = journey.apply.structured_content
        assert journey.apply.is_error and error["code"] == "approval_required"
        assert "tct plan approve" in error["hint"]
        assert snapshot(sirh) == before
        async with DaemonClient(daemon_home) as person:  # `tct plan approve`, outside the model
            kb = (await person.open_kb(sirh))["kb_id"]
            await person.call(
                "plan.approve",
                {"kb": kb, "plan_id": journey.plan_id, "confirm_token": journey.token},
            )
        await runtime.apply(journey, with_token=True)
        assert journey.job is not None and journey.job["result"]["state"] == "applied"
    assert snapshot(sirh) != before
    assert tct(daemon_home, sirh, "undo").returncode == 0
    assert snapshot(sirh) == before


async def test_the_surface_offers_no_way_to_delete_approve_or_undo(daemon_home: TctHome) -> None:
    named = ("delete", "purge", "undo", "restore", "approve", "remove", "erase")
    described = (
        "delete",
        "purge",
        "undo",
    )  # a description may say the user approves, or "never erased"
    async with Client(server_params(daemon_home)) as client:
        for tool in (await client.list_tools()).tools:
            assert not [w for w in named if w in tool.name], tool.name
            text = (tool.description or "").casefold()
            assert not [w for w in described if w in text], (tool.name, text)


async def idle(person: DaemonClient, kb: str) -> None:
    """Wait until the daemon runs no job on the base (the file watcher scans after a change)."""
    for _ in range(300):
        if not (await person.call("kb.status", {"kb": kb}))["jobs"]:
            return
        await asyncio.sleep(0.1)
    raise AssertionError("the base stays busy")


async def test_apply_then_undo_restores_random_plans(daemon_home: TctHome, sirh: Path) -> None:
    """Property check with fixed seeds: any mix of moves, renames and trashes undoes cleanly."""
    before = snapshot(sirh)
    paths = sorted(before)
    applied = 0
    async with DaemonClient(daemon_home) as person:
        kb = (await person.open_kb(sirh))["kb_id"]
        for seed in range(5):
            rng = random.Random(seed)
            picked = rng.sample(paths, 6)
            ops = [
                {"op": "move", "path": picked[0], "dest_dir": f"Moved{seed}"},
                {"op": "move", "path": picked[1], "dest_dir": f"Moved{seed}/Deep/Er"},
                {"op": "rename", "path": picked[2], "new_name": f"renamed-{seed}.txt"},
                {"op": "trash", "path": picked[3], "reason": "property check"},
                {"op": "trash", "path": picked[4], "reason": "property check"},
            ]
            plan = await person.call("plan.create", {"kb": kb, "title": f"random {seed}"})
            await person.call("plan.add_ops", {"kb": kb, "plan_id": plan["plan_id"], "ops": ops})
            shown = await person.call("plan.preview", {"kb": kb, "plan_id": plan["plan_id"]})
            if not shown["ok"]:
                continue  # a name clash on this seed: the preview refuses, nothing to undo
            await person.call(
                "plan.approve",
                {"kb": kb, "plan_id": plan["plan_id"], "confirm_token": shown["confirm_token"]},
            )
            await idle(person, kb)
            started = await person.call(
                "plan.apply",
                {"kb": kb, "plan_id": plan["plan_id"], "confirm_token": shown["confirm_token"]},
            )
            job = await person.job_wait(started["job_id"], 120)
            assert job["state"] == "succeeded", job
            assert snapshot(sirh) != before
            applied += 1
            await idle(person, kb)
            await person.call("plan.undo", {"kb": kb, "plan_id": plan["plan_id"]})
            assert snapshot(sirh) == before, f"seed {seed}"
    assert applied >= 3, applied
