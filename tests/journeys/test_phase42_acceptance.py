"""Phase 42 acceptance (ROADMAP AQ1): the user finds what telcontar could not read, describes it, and
sees it go, by the commands the app calls.

* BL11 and BL46 together: the health check of a base that was just opened names a document to read by
  hand; the user types what it is; the document leaves the list, a model cannot write over it, and the
  next check has nothing new to say.

Also part of this acceptance, tested where the code is:

* commands on demand (BL3): ``tests/cli/test_cli_startup.py``;
* the list, the fields and what never opens (BL46): ``tests/core/test_by_hand.py``,
  ``views/test/hand.test.jsx``. A file that really opens on Windows is not proven by a test;
* the value of a document (BL7): the same rule everywhere in ``tests/mcp/test_prompts.py``, the corpora
  in ``tests/corpusgen/test_phenomena.py``. The agreement of a real model is a record, not a test:
  ``docs/developer/v2/specs/testing-validation.md``;
* the health check (BL11): ``tests/core/test_check_new.py``, ``views/test/health.test.jsx``;
* the services (BL48): ``tests/agent/test_providers.py``, ``views/test/settings.test.jsx``;
* the errors (BL50): ``tests/core/test_logs.py``, ``views/test/settings.test.jsx``,
  ``views/test/app.test.jsx``;
* with and without telcontar (BL49): ``tests/benchmarks/test_compare.py`` and
  ``tests/benchmarks/test_headless.py`` test what surrounds the model; its figures are a record too.
"""

from contextlib import suppress
from pathlib import Path

from telcontar.core.errors import TctError
from tests.support.scan import open_client, put, scan_result, start


async def test_the_user_reads_what_telcontar_could_not(tct_home: Path, tmp_path: Path) -> None:
    root = tmp_path / "base"
    put(root, "notes.txt", "a note about the roof")
    put(root, "lease.pdf", "not a pdf")
    async with open_client(tct_home) as client:
        kb = await start(client, root, "generic")
        await scan_result(client, kb)
        for name in ("notes.txt", "lease.pdf"):
            with suppress(TctError):
                await client.call("doc.text", {"kb": kb, "doc": name})
        assert (await client.call("kb.check_new", {"kb": kb}))["new"] == {"read_by_hand": 1}

        shown = await client.call("doc.by_hand", {"kb": kb})
        assert shown["unread"] == 1
        lease = next(item for item in shown["items"] if item["path"] == "lease.pdf")
        doc = lease["doc_id"]
        typed = {"title": "Lease of the house", "type": shown["types"][0]["id"], "summary": "x"}
        assert {f["id"] for f in shown["fields"] if f["required"]} == set(typed)
        fields = {name: {"value": value, "source": "human"} for name, value in typed.items()}
        await client.call("doc.set_metadata", {"kb": kb, "doc": doc, "fields": fields})

        after = await client.call("doc.by_hand", {"kb": kb})
        assert doc not in [item["doc_id"] for item in after["items"]] and after["unread"] == 0
        guess = {
            "title": {"value": "Unknown", "source": "fulltext", "confidence": 0.9, "producer": "m"}
        }
        with suppress(TctError):  # refused, or kept beside: the user's word stays the value
            wire = {"kb": kb, "doc": doc, "fields": guess}
            await client.engine.call("doc.set_metadata", wire, actor="mcp:model")
        kept = await client.call("doc.get", {"kb": kb, "doc": doc})
        assert kept["fields"]["title"]["value"] == "Lease of the house"
        assert (await client.call("kb.check_new", {"kb": kb}))["new"] == {}
