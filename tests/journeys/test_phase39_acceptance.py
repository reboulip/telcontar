"""Phase 39 acceptance (ROADMAP AN20): the assistant and the app, on a fake provider.

* an analysis from the app (#88, #89): the user prepares it, agrees to the estimate, stops it,
  starts it again, then asks for the whole text. Every document ends with a type of the profile and
  none is set aside because it was read twice;
* the assistant knows the app (#91): what the provider receives says where it runs, on a base that
  is open, and the help skill has the names of the screens in the user's language. What a real model
  answers is for Gate G6.

Also part of this acceptance, tested where the code is:

* the dialogue analyses a base whose resources it cannot read (#89): ``tests/agent/test_analysis.py``;
* the analysis panel, its states and its way back (#88): ``views/test/analysis.test.jsx``;
* prepare a profile, save it, analyse with its types (#90): ``tests/agent/test_profile_journey.py``;
* the line break around a tool call (#87), a journey with no text (#85): ``tests/agent/test_chat.py``;
  Ctrl+Enter (#85): ``views/test/dialogue.test.jsx``;
* the Explorer menu in the setup (#83): ``tests/install/test_setup.py``,
  ``tests/core/test_commands_setup.py`` and ``views/test/settings.test.jsx``;
* the languages of the documentation (#82): ``tests/packaging/test_docs_languages.py`` and the docs
  step of ``ci.yml``;
* several documents at once: ``tests/agent/test_driver.py``.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from telcontar.agent import providers
from telcontar.core.client import InProcessClient
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import UserConfig
from tests.agent.test_analysis import headless
from tests.journeys.test_phase37_acceptance import APP, ENDED, KEY, dialogue_turn, priced
from tests.support.fake_llm import FakeLLM, Step, Turn, script
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import base_of, open_client, scan_result, start

DOCUMENTS = 8


@pytest.fixture
async def opened(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[InProcessClient, str]]:
    store = KeyStore(InMemoryKeyring())
    store.set("fake", KEY)
    monkeypatch.setattr(providers, "make_keystore", lambda: store)
    root = tmp_path / "home"
    root.mkdir()
    for n in range(DOCUMENTS):
        (root / f"note {n}.txt").write_text(
            f"Invoice {n} from Acme for {n} oak tables, due on 1 March 2026.", encoding="utf-8"
        )
    async with open_client(tct_home) as client:
        kb = await start(client, root, "generic")
        await scan_result(client, kb)
        yield client, kb


async def test_the_user_analyses_a_base_from_the_app_stops_and_goes_on(
    opened: tuple[InProcessClient, str],
) -> None:
    client, kb = opened

    async def app(method: str, **params: Any) -> dict[str, Any]:
        return dict(await client.engine.call(method, params, actor=APP))

    async def prepare(depth: str) -> dict[str, Any]:
        started = await app("kb.analyze", kb=kb, depth=depth, embedded=True)
        done = await client.job_wait(started["job_id"])
        assert done["state"] == "succeeded", done
        return dict(done["result"])

    async def serve(work: dict[str, Any], stop: bool = False) -> dict[str, Any]:
        tokens = work["estimate"]["runtime_tokens"]
        wire = {"kb": kb, "worklist_id": work["worklist_id"], "budget_tokens": tokens}
        job_id = (await app("runtime.serve", **wire))["job_id"]
        while (job := await app("job.status", job_id=job_id))["state"] not in ENDED:
            if stop and job["progress"]["done"]:
                await app("job.cancel", job_id=job_id)
                stop = False
            await asyncio.sleep(0.05)
        assert job["state"] == "succeeded", job
        assert job["progress"]["total"] == work["items"]
        return dict(job["result"])

    async def levels() -> list[str]:
        return [d["level"] for d in (await app("doc.list", kb=kb))["items"]]

    with FakeLLM(key=KEY) as fake:
        write = headless(fake)

        def model(turn: Turn) -> Step | str:
            time.sleep(0.05)
            return write(turn)

        fake.policy = model
        client.engine.config = priced(fake.url)
        work = await prepare("L2")
        assert work["items"] == DOCUMENTS and work["estimate"]["runtime_price_usd"] > 0
        assert not fake.requests  # nothing leaves before the user agrees
        first = await serve(work, stop=True)
        assert first["stopped"] == "cancelled" and first["remaining"] > 0
        assert first["total_tokens"] > 0

        work = await prepare("L2")
        assert work["counts"]["skipped"] == 0 and 0 < work["items"] < DOCUMENTS
        assert (await serve(work))["stopped"] == "done"
        assert await levels() == ["L2"] * DOCUMENTS
        assert (await prepare("L2"))["items"] == 0

        assert (await serve(await prepare("L3")))["stopped"] == "done"
        assert await levels() == ["L3"] * DOCUMENTS
    known = {t["id"] for t in (await app("kb.profile", kb=kb))["document_types"]}
    for doc in (await app("doc.list", kb=kb))["items"]:
        got = await app("doc.get", kb=kb, doc=doc["doc_id"])
        assert got["fields"]["type"]["value"] in known
    assert len(list(base_of(client, kb).records.live("ku"))) == DOCUMENTS


async def test_the_assistant_is_told_where_it_runs_and_finds_the_screens_in_french(
    opened: tuple[InProcessClient, str],
) -> None:
    client, kb = opened
    with FakeLLM(script(("load_capability", {"id": "tct-help"})), key=KEY) as fake:
        config = priced(fake.url).model_dump() | {"language": "fr"}
        client.engine.config = UserConfig.model_validate(config)
        asked = {"kb": kb, "text": "Où est-ce que je modifie le profil ?"}
        await dialogue_turn(client, asked)
    first, second = (json.loads(r["body"]) for r in fake.requests)
    told = json.dumps(first, ensure_ascii=False)
    assert "never ask for the path" in told and 'written in \\"fr\\"' in told
    assert "Modifier le profil de cette base" not in told  # the table is loaded on demand
    assert "Modifier le profil de cette base" in json.dumps(second, ensure_ascii=False)
