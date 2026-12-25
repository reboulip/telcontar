"""Phase 41 acceptance (ROADMAP AP1): scans, images and one convention for a base, on a fake provider.

* scans and images (BL18, BL45): in the app's conversation, the assistant reads a scanned letter, looks
  at its page as an image, and records the title; the picture reaches the model as an image;
* naming (BL1): with a convention already approved, the assistant renames the whole base with one tool
  and no question; the dashboard's survey says so before and after; one undo gives the old names back.

Also part of this acceptance, tested where the code is:

* one window (BL2): ``tests/web/test_window.py`` (a real Edge, in ``ci-windows.yml``, x64 and ARM64),
  ``tests/web/test_app_routes.py``, ``tests/daemon/test_app_link.py``, ``views/test/app.test.jsx``;
* the row of the dashboard (BL1): ``views/test/naming.test.jsx``;
* the first search (BL4): ``benchmarks/dialogue.py``, run by hand in ``ci-windows.yml``;
* scans (BL18): the pages read, the personal data, the older TIFF markers, and the real model where its
  weights are (``TCT_TEST_MODELS``): ``tests/core/test_extraction_scans.py``. Accuracy:
  ``benchmarks/ocr.py``;
* the check of an image before it leaves (BL45): ``tests/core/test_commands_doc_image.py``;
* reliability (BL29, BL36, BL39, BL40): ``tests/core/test_machine_policy_windows.py``,
  ``tests/mcp/test_server.py``, ``tests/corpusgen/test_phenomena.py``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from telcontar.agent import providers
from telcontar.core.client import InProcessClient
from telcontar.core.extraction import process, scans
from telcontar.core.safety.keystore import KeyStore
from tests.journeys.test_phase35_acceptance import files, undo
from tests.journeys.test_phase37_acceptance import ENDED, KEY, dialogue_turn, priced
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, Step, Turn
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import open_client, put, scan_result, start


@pytest.fixture
async def opened(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[InProcessClient, str, Path]]:
    store = KeyStore(InMemoryKeyring())
    store.set("fake", KEY)
    monkeypatch.setattr(providers, "make_keystore", lambda: store)
    monkeypatch.setattr(scans, "model_files", lambda *_: ["model"])
    monkeypatch.setattr(process, "read_scan", lambda *_: ("Lease of the house", 1))
    root = tmp_path / "home"
    put(root, "in/note.txt", "a note")
    Image.new("RGB", (300, 400), "white").save(root / "in" / "scan 1.pdf")
    async with open_client(tct_home) as client:
        kb = await start(client, root, "generic")
        await scan_result(client, kb)
        yield client, kb, root


def journey(turn: Turn) -> Step | str:
    if (text := turn.result("doc_text")) is None:
        return "doc_text", {"doc": "in/scan 1.pdf"}
    if turn.result("doc_image") is None:
        return "doc_image", {"doc": "in/scan 1.pdf", "page": text["scanned_pages"][0]}
    if turn.result("doc_set_metadata") is None:
        field = {"value": "Lease", "source": "excerpt", "confidence": 0.9, "producer": "fake@1"}
        return "doc_set_metadata", {"doc": "in/scan 1.pdf", "fields": {"title": field}}
    if (renamed := turn.result("naming_apply")) is None:
        return "naming_apply", {}
    job = turn.result("job_status")
    if job is None or job["state"] not in ENDED:
        return "job_status", {"job_id": renamed["job_id"]}
    return FINAL_TEXT


async def test_a_scan_is_read_seen_named_and_renamed_with_no_question(
    opened: tuple[InProcessClient, str, Path],
) -> None:
    client, kb, root = opened
    before = files(root)
    rules = {"naming": {"pattern": "{title}"}}
    made = await client.call("policy.propose", {"kb": kb, "policy": rules, "rationale": "names"})
    await client.call("policy.approve", {"kb": kb, "digest": made["digest"]})
    with FakeLLM(journey, key=KEY) as fake:
        client.engine.config = priced(fake.url)
        asked: dict[str, Any] = {"kb": kb, "text": "Name the scan"}
        done = await dialogue_turn(client, asked)
    assert done["state"] == "succeeded", done["error"]
    assert done["asked"] == []

    last = fake.requests[-1]
    assert "Lease of the house" in json.dumps(last["turn"].result("doc_text"))
    assert "data:image/jpeg;base64," in json.dumps(json.loads(last["body"])["messages"])
    assert last["turn"].result("naming_apply")["renames"] == 1
    assert {p.name for p in (root / "in").iterdir()} == {"Lease.pdf", "note.txt"}
    assert (await client.call("naming.survey", {"kb": kb}))["to_rename"] == 0

    hits = await client.call("kb.search", {"kb": kb, "query": "house"})
    assert [hit["path"] for hit in hits["hits"]] == ["in/Lease.pdf"]
    await undo(client, kb, last["turn"].result("naming_apply")["plan_id"])
    assert files(root) == before
