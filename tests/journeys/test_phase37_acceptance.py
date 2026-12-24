"""Phase 37 acceptance (ROADMAP AL6): the local app, the embedded runtime and the setup wizard.

* headless (``tct analyze --run``, ``tct ventilate --llm``, as a scheduled task with ``--yes``):
  the embedded runtime, on a fake provider at the user's price, analyses then files the ``sirh`` S
  corpus, each run with its cost report;
* one interactive journey in the embedded runtime (G4 D-02), as the app's dialogue screen runs it:
  the ``check`` prompt reads the status and the duplicates, makes a trash plan that waits for the
  user, the user approves it in the app, it is applied, then undone byte for byte;
* one language switch moves the app, the prompts, the server instructions and the runtime's
  instructions; a base's pin wins over it.

Also part of this acceptance, tested where the code is:

* views: the component tests of every shared view run in the bridge, local and app adapters and
  in an MCP Apps host, the SDK's own ``AppBridge`` (``views/test/adapters.js``); the app-only
  screens with the app transport (``app``, ``settings``, ``dialogue`` tests);
* wizard: the answer-file run, then a second run that changes nothing
  (``tests/install/test_setup.py``, in CI); the app's wizard applies the plan it showed and
  re-runs empty (``tests/core/test_commands_setup.py``);
* catalogues: no key missing in any language (``tests/web/test_catalogues.py``);
* HTTP: no token, a foreign ``Origin`` or ``Host`` is refused (``tests/web/test_http.py``).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from benchmarks.corpusgen.cache import ensure_corpus
from telcontar.agent import providers
from telcontar.cli.app import make_client
from telcontar.core.client import InProcessClient
from telcontar.core.safety.keystore import KeyStore
from telcontar.core.userconfig import UserConfig
from telcontar.mcp.prompts import BODY, prompt_text
from telcontar.mcp.run import resolve_language
from telcontar.mcp.server import build_server
from telcontar.mcp.strings import INSTRUCTIONS
from tests.agent.test_driver import summarise_each
from tests.cli.test_cli_plan import as_json, tct
from tests.cli.test_cli_runtime_run import KEY, place_all, provider, taxonomy_without_rules
from tests.journeys.test_phase35_acceptance import files, undo
from tests.support.corpora import copy_corpus
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, Step, Turn
from tests.support.keyring import InMemoryKeyring
from tests.support.scan import open_client, scan_result, start

__all__ = ["provider"]
APP = "app"  # the actor of the app's session: the user
ENDED = {"succeeded", "failed", "cancelled", "interrupted"}


@pytest.fixture
def sirh(tmp_path: Path) -> Path:
    root = tmp_path / "base"
    truth = copy_corpus(ensure_corpus("sirh", "S"), root)
    tct("init", str(root), "--profile", truth["profile"])
    tct("scan", "--kb", str(root))
    return root


def test_headless_runs_analyse_then_file_the_sirh_corpus_with_their_cost(
    sirh: Path, provider: FakeLLM
) -> None:
    provider.policy = summarise_each
    analysed = as_json("analyze", "--kb", str(sirh), "--run", "--yes")["served"]
    assert analysed["stopped"] == "done" and analysed["remaining"] == 0, analysed
    assert analysed["items"] > 10 and analysed["requests"] == len(provider.requests)
    assert analysed["price_usd"] > 0 and analysed["input_tokens"] > 0

    taxonomy_without_rules(sirh)
    provider.policy = place_all
    filed = as_json("ventilate", "--kb", str(sirh), "--llm", "--yes")
    served, counts = filed["served"], filed["counts"]
    assert served["stopped"] == "done" and served["price_usd"] > 0, filed
    # each document the model was given is placed, copies included (one item per document)
    assert counts["llm"] == served["items"] == filed["moves"] > 100
    # AL8: the model's placements at or above the policy's threshold conform, so the default
    # approval mode applies the plan with nobody there
    assert filed["state"] == "applied" and (sirh / "Text").is_dir()
    # what stays for the user has no text a model can read (system files, protected, pictures)
    assert counts["undecided"] == counts["documents"] - counts["llm"]
    assert asyncio.run(left_for_a_model(sirh, filed["run_id"])) == 0


async def left_for_a_model(root: Path, run_id: str) -> int:
    async with make_client() as client:
        kb = (await client.open_kb(str(root)))["kb_id"]
        started = await client.call(
            "kb.analyze", {"kb": kb, "selection": {"placement_run": run_id}}
        )
        done = await client.job_wait(started["job_id"])
        return int(done["result"]["items"])


def check_journey(turn: Turn) -> Step | str:
    """The model of the ``check`` prompt: status, duplicates, a trash plan, its preview, then
    applying it (the server asks the user) and following the job."""
    found, made, shown = (turn.result(t) for t in ("kb_duplicates", "plan_create", "plan_preview"))
    started = turn.result("plan_apply")
    if turn.result("kb_status") is None:
        return "kb_status", {}
    if found is None:
        return "kb_duplicates", {}
    if made is None:
        why = "Keep one copy of each identical file; the others go to the trash."
        return "plan_create", {"title": "Trash the duplicate copies", "rationale": why}
    if turn.result("plan_add_ops") is None:
        copies = [c["path"] for group in found["groups"] for c in group["copies"]]
        ops = [{"op": "trash", "path": path} for path in copies]
        return "plan_add_ops", {"plan_id": made["plan_id"], "ops": ops}
    if shown is None:
        return "plan_preview", {"plan_id": made["plan_id"]}
    if started is None:
        token = shown["confirm_token"]
        return "plan_apply", {"plan_id": made["plan_id"], "confirm_token": token}
    status = turn.result("job_status")
    if "job_id" in started and (status is None or status["state"] not in ENDED):
        return "job_status", {"job_id": started["job_id"]}
    return FINAL_TEXT


@pytest.fixture
async def scanned(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[InProcessClient, str, Path]]:
    store = KeyStore(InMemoryKeyring())
    store.set("fake", KEY)
    monkeypatch.setattr(providers, "make_keystore", lambda: store)
    root = tmp_path / "base"
    truth = copy_corpus(ensure_corpus("sirh", "S"), root)
    async with open_client(tct_home) as client:
        kb = await start(client, root, truth["profile"])
        await scan_result(client, kb)
        yield client, kb, root


def priced(url: str, **more: Any) -> UserConfig:
    entry = {"base_url": url, "model": "fake-model", "price_input_per_m": 1.0}
    entry["price_output_per_m"] = 2.0
    return UserConfig.model_validate(
        {"runtime": {"provider": "fake"}, "providers": {"fake": entry}, **more}
    )


async def dialogue_turn(client: InProcessClient, wire: dict[str, Any]) -> dict[str, Any]:
    """Run a turn as the app's dialogue screen does: poll the job and the chat's events; answer
    each question of the server as the user, here by accepting it as shown."""
    engine = client.engine
    started = await engine.call("runtime.chat", wire, actor=APP)
    since, asked = 0, []
    while True:
        job = await engine.call("job.status", {"job_id": started["job_id"]}, actor=APP)
        page = await engine.call(
            "runtime.chat_events", {"chat_id": started["chat_id"], "since": since}, actor=APP
        )
        since = page["next"]
        for event in page["events"]:
            if event["type"] == "runtime.chat.ask":
                asked.append(event)
                answer = {"request_id": event["request_id"], "action": "accept"}
                content = {"approve": event["schema"]["properties"]["approve"]["default"]}
                await engine.call("runtime.answer", {**answer, "content": content}, actor=APP)
        if job["state"] in ENDED:
            return {**job, "asked": asked}
        await asyncio.sleep(0.05)


async def test_the_check_journey_runs_in_the_apps_dialogue_and_is_undone(
    scanned: tuple[InProcessClient, str, Path],
) -> None:
    client, kb, root = scanned
    duplicates = await client.call("kb.duplicates", {"kb": kb})
    assert duplicates["extra"] > 0  # the corpus plants exact copies
    before = files(root)
    with FakeLLM(check_journey, key=KEY) as fake:
        client.engine.config = priced(fake.url)
        done = await dialogue_turn(
            client, {"kb": kb, "text": "Clean up the base", "prompt": "check"}
        )
    assert done["state"] == "succeeded", done["error"]
    report = done["result"]
    assert report["tools"][:6] == [
        "kb_status",
        "kb_duplicates",
        "plan_create",
        "plan_add_ops",
        "plan_preview",
        "plan_apply",
    ]
    assert report["stopped"] == "done" and report["price_usd"] > 0
    [asked] = done["asked"]  # the plan waited for the user, who approved it in the app
    assert "plan" in asked["message"] and "trash" in asked["message"]
    applied = fake.requests[-1]["turn"].result("job_status")
    assert applied["state"] == "succeeded", applied
    plan_id = fake.requests[-1]["turn"].result("plan_create")["plan_id"]
    copies = [c["path"] for g in duplicates["groups"] for c in g["copies"]]
    assert not any((root / path).exists() for path in copies)
    assert all((root / g["canonical"]["path"]).is_file() for g in duplicates["groups"])

    await undo(client, kb, plan_id)
    assert files(root) == before


async def test_one_language_switch_moves_the_app_the_prompts_and_both_instructions(
    scanned: tuple[InProcessClient, str, Path],
) -> None:
    client, kb, root = scanned
    await client.engine.call("settings.save", {"language": "fr"}, actor=APP)  # the app's Settings
    assert (await client.engine.call("settings.get", {}, actor=APP))["language"] == "fr"

    async def factory(_name: str) -> Any:
        raise AssertionError("listing needs no base")

    listed = (await client.call("doc.list", {"kb": kb, "limit": 200}))["items"]
    mails = [d["doc_id"] for d in listed if d["path"].endswith(".eml")]  # text a model reads
    titles = {}
    for one, pin, lang in ((mails[0], None, "fr"), (mails[1], "de", "de")):  # then the pin
        await client.call("kb.set_lang", {"kb": kb, "lang": pin})
        assert resolve_language(None, str(root)) == lang
        async with Client(build_server(factory, lang)) as session:
            assert session.instructions == INSTRUCTIONS[lang]
            titles[lang] = {p.name: p.title for p in (await session.list_prompts()).prompts}
        assert prompt_text("check", lang, None, "").startswith(BODY["check"][lang].split("{")[0])

        with FakeLLM(summarise_each, key=KEY) as fake:  # the runtime reads the same instructions
            client.engine.config = priced(fake.url, language="fr")
            selection = {"docs": [one]}
            started = await client.call("kb.analyze", {"kb": kb, "selection": selection})
            work = (await client.job_wait(started["job_id"]))["result"]
            wire = {"kb": kb, "worklist_id": work["worklist_id"], "budget_tokens": 1_000_000}
            served = await client.call("runtime.serve", wire)
            assert (await client.job_wait(served["job_id"]))["state"] == "succeeded"
        sent = json.dumps(json.loads(fake.requests[0]["body"]), ensure_ascii=False)
        assert INSTRUCTIONS[lang].splitlines()[0] in sent
    assert (titles["fr"]["check"], titles["de"]["check"]) == ("Bilan de santé", "Gesundheitscheck")
