"""``tct policy``: shown to anyone, approved only by a person at a terminal."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from telcontar.cli.app import make_client
from telcontar.cli.commands import plan as plan_cli
from tests.cli.test_cli_plan import as_json, base, tct

__all__ = ["base"]


def test_a_proposal_is_approved_only_at_a_terminal(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "no policy yet" in tct("policy", "show", "--kb", str(base)).output

    async def propose() -> None:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            body = {"categories": [{"id": "docs", "name": "docs"}]}
            await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})
            await client.call("taxonomy.save", {"kb": kb, "status": "validated"})
            rules = {"structure": {"taxonomy_version": 1}, "trash_criteria": ["empty_file"]}
            await client.call("policy.propose", {"kb": kb, "policy": rules, "rationale": "tidy"})

    asyncio.run(propose())
    refused = as_json("policy", "approve", "--kb", str(base), code=3)
    assert refused["error"]["data"]["reason"] == "person_needed"
    monkeypatch.setattr(plan_cli, "interactive", lambda: True)
    tct("policy", "approve", "--kb", str(base), input="n\n", code=3)
    assert "approved" not in tct("policy", "show", "--kb", str(base)).output
    assert as_json("policy", "approve", "--kb", str(base), input="y\n")["status"] == "approved"
    assert "in force" in tct("policy", "show", "--kb", str(base)).output
    assert as_json("policy", "revoke", "--kb", str(base))["revoked"] == [2]  # v1: the default
