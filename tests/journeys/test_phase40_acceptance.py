"""Phase 40 acceptance (ROADMAP AO13): navigation, review and renaming, on a fake provider.

* renaming by a convention (#97): on a base without a taxonomy, the assistant proposes a naming
  convention in the app's conversation; the user approves it once, seeing names before and after;
  the files are renamed, except the one whose title is not sure; one undo gives every old name back.

Also part of this acceptance, tested where the code is:

* renaming (#97): a name that differs from the convention, or that rests on a missing field or one
  below the threshold, never runs without approval, and ``always`` or a stricter machine policy
  still asks: ``tests/core/test_policy.py``, ``tests/core/test_naming_apply.py``; ``tct rename``:
  ``tests/cli/test_cli_rename.py``; the policy view: ``views/test/plan.test.jsx``; documents added
  later get their name when they are filed: ``tests/core/test_policy_in_force.py``;
* the map of the base (#92): the documents at the root, and the boxes by knowledge units:
  ``views/test/dashboard.test.jsx``;
* reading a base in Claude Desktop (#94): the texts name the tools before the resources:
  ``tests/mcp/test_prompts.py`` and ``tests/mcp/test_server.py``. How often Claude Desktop asks is
  for Gate G7;
* navigation (#95): the address of a conversation, the way back to the list and the journeys on the
  dashboard: ``views/test/dialogue.test.jsx``, ``views/test/app.test.jsx``;
* the review view (#96): no gesture on a row saves anything before the button, a choice ticks its
  row: ``views/test/review.test.jsx``; a run in several batches shows one view:
  ``tests/mcp/test_views.py``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.agent import providers
from telcontar.core.client import InProcessClient
from telcontar.core.safety.keystore import KeyStore
from tests.journeys.test_phase35_acceptance import files, undo
from tests.journeys.test_phase37_acceptance import ENDED, KEY, dialogue_turn, priced
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, Step, Turn
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import open_client, put, scan_result, start

READ = {
    "in/scan 1.txt": ("Lease", 0.9),
    "in/scan 2.txt": ("Quote", 0.85),
    "in/a.txt": ("Memo", 0.5),
}


@pytest.fixture
async def opened(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[InProcessClient, str, Path]]:
    store = KeyStore(InMemoryKeyring())
    store.set("fake", KEY)
    monkeypatch.setattr(providers, "make_keystore", lambda: store)
    root = tmp_path / "home"
    for path in READ:
        put(root, path, f"text of {path}")
    async with open_client(tct_home) as client:
        kb = await start(client, root, "generic")
        await scan_result(client, kb)
        yield client, kb, root


def rename_journey(turn: Turn) -> Step | str:
    """The model of the health check: it records the titles it read, then proposes one pattern."""
    written = [r for r in turn.results if r[0] == "doc_set_metadata"]
    if len(written) < len(READ):
        path, (title, sure) = list(READ.items())[len(written)]
        field = {"value": title, "source": "excerpt", "confidence": sure, "producer": "fake@1"}
        return "doc_set_metadata", {"doc": path, "fields": {"title": field}}
    made = turn.result("policy_propose")
    if made is None:
        rules = {"naming": {"pattern": "{title}"}}
        return "policy_propose", {"policy": rules, "rationale": "Readable names."}
    job = turn.result("job_status")
    if job is None or job["state"] not in ENDED:
        return "job_status", {"job_id": made["renamed"]["job_id"]}
    return FINAL_TEXT


async def test_one_approval_of_a_convention_renames_and_one_undo_goes_back(
    opened: tuple[InProcessClient, str, Path],
) -> None:
    client, kb, root = opened
    before = files(root)
    with FakeLLM(rename_journey, key=KEY) as fake:
        client.engine.config = priced(fake.url)
        asked: dict[str, Any] = {"kb": kb, "text": "The names are a mess", "prompt": "check"}
        done = await dialogue_turn(client, asked)
    assert done["state"] == "succeeded", done["error"]
    assert "policy_propose" in json.dumps(json.loads(fake.requests[0]["body"])["messages"])

    [form] = done["asked"]  # one approval: the convention, never the plan
    assert "scan 1.txt → Lease.txt" in form["message"]
    made = fake.requests[-1]["turn"].result("policy_propose")
    renamed = made["renamed"]
    assert (renamed["renames"], renamed["left_aside"]) == (2, {"not_sure": 1})
    assert renamed["least_sure"][0]["name"] == "Quote.txt"
    assert {p.name for p in (root / "in").iterdir()} == {"Lease.txt", "Quote.txt", "a.txt"}

    await undo(client, kb, renamed["plan_id"])
    assert files(root) == before
