"""``tct taxonomy``: show, and validation by a person at a terminal."""

from __future__ import annotations

from pathlib import Path

import pytest

from telcontar.cli.commands import plan as plan_cli
from tests.cli.test_cli_plan import as_json, base, tct

__all__ = ["base"]


def test_a_template_draft_is_shown_and_validated_only_at_a_terminal(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "no taxonomy yet" in tct("taxonomy", "show", "--kb", str(base)).output
    refused = as_json("taxonomy", "validate", "--kb", str(base), code=3)
    assert refused["error"]["data"]["reason"] == "person_needed"

    from telcontar.cli.app import make_client

    import asyncio

    async def draft() -> None:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            body = {"categories": [{"id": "docs", "name": "docs"}]}
            await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})

    asyncio.run(draft())
    assert "docs  [docs]" in tct("taxonomy", "show", "--kb", str(base)).output
    monkeypatch.setattr(plan_cli, "interactive", lambda: True)
    tct("taxonomy", "validate", "--kb", str(base), input="n\n", code=3)
    done = as_json("taxonomy", "validate", "--kb", str(base), input="y\n")
    assert done["status"] == "validated"


def test_validating_at_the_terminal_says_it_puts_a_policy_in_force(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from telcontar.cli.app import make_client

    async def draft() -> None:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            body = {"categories": [{"id": "docs", "name": "docs"}]}
            await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})

    asyncio.run(draft())
    monkeypatch.setattr(plan_cli, "interactive", lambda: True)
    done = tct("taxonomy", "validate", "--kb", str(base), input="y\n")
    assert "sure filings then run without asking you" in " ".join(done.stderr.split())
    assert "taxonomy v1 is validated; policy v1 in force" in done.stdout
