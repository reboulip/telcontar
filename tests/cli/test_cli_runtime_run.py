"""``tct analyze --run`` and ``tct ventilate --llm`` (AL3b): the estimate first, the user's
agreement (a terminal, or ``--yes``), then the embedded runtime serves the worklist."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from telcontar.agent import providers
from telcontar.cli.app import make_client
from telcontar.cli.commands import plan
from telcontar.core.home import TctHome
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import update_user_config
from tests.cli.test_cli_plan import as_json, base, tct
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, Step, Turn, script
from tests.support.keyring import InMemoryKeyring

__all__ = ["base"]
KEY = "sk-test-not-a-real-key"


@pytest.fixture
def provider(tct_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeLLM]:
    """A provider on 127.0.0.1 with a key in a keyring of the test and a price the user set."""
    store = KeyStore(InMemoryKeyring())
    store.set("fake", KEY)
    monkeypatch.setattr(providers, "make_keystore", lambda: store)
    with FakeLLM(script(), key=KEY) as fake:
        entry = {
            "base_url": fake.url,
            "model": "fake-model",
            "price_input_per_m": 1.0,
            "price_output_per_m": 2.0,
        }
        changes = {"runtime": {"provider": "fake"}, "providers": {"fake": entry}}
        update_user_config(TctHome(tct_home), changes)
        yield fake


def test_a_run_needs_the_users_agreement_then_serves_the_worklist(
    base: Path, provider: FakeLLM, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = tct("analyze", "--kb", str(base), "--run", code=3)  # no terminal, no --yes
    assert "--yes" in refused.output and "about" in refused.output and not provider.requests
    monkeypatch.setattr(plan, "interactive", lambda: True)
    declined = tct("analyze", "--kb", str(base), "--run", input="n\n", code=3)
    assert "not run" in declined.output and not provider.requests
    served = as_json("analyze", "--kb", str(base), "--run", "--yes")["served"]
    assert served["stopped"] == "done" and served["items"] >= 1 and served["remaining"] == 0
    assert served["requests"] == len(provider.requests) and served["price_usd"] > 0
    human = tct("analyze", "--kb", str(base), "--run", "--yes").output
    assert "tct-analyse-document" not in human


def taxonomy_without_rules(base: Path) -> None:
    async def save() -> None:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            body = {"categories": [{"id": "text", "name": "Text"}, {"id": "misc", "name": "Misc"}]}
            await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})
            await client.call("taxonomy.save", {"kb": kb, "status": "validated"})

    asyncio.run(save())


def place_all(turn: Turn) -> Step | str:
    batch = json.loads(turn.prompt.split("\n\n", 1)[1])
    if turn.result("placement_set") is not None:
        return FINAL_TEXT
    found = re.search(r'run_id "([^"]+)"', turn.prompt)
    placed = [{"doc": i["doc_id"], "category": "text", "confidence": 0.95} for i in batch["items"]]
    return "placement_set", {"placements": placed, "run_id": found and found[1]}


def test_ventilate_llm_places_what_the_local_stages_left(
    base: Path, provider: FakeLLM, tct_home: Path
) -> None:
    taxonomy_without_rules(base)
    update_user_config(TctHome(tct_home), {"approval": {"mode": "never"}})
    provider.policy = place_all
    without = as_json("ventilate", "--kb", str(base))
    assert without["counts"]["undecided"] == without["counts"]["documents"] > 0
    done = as_json("ventilate", "--kb", str(base), "--llm", "--yes")
    assert done["served"]["items"] == done["counts"]["llm"] == done["counts"]["documents"]
    assert done["counts"]["undecided"] == 0 and done["state"] == "applied"
    assert (base / "Text").is_dir()
