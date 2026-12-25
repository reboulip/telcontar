"""``tct ventilate``: it places, then applies only what needs no one."""

from __future__ import annotations

import asyncio
from pathlib import Path

from telcontar.cli.app import make_client
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from tests.cli.test_cli_plan import as_json, base, tct
from tests.support.scan import put

__all__ = ["base"]


def _taxonomy(base: Path) -> None:
    async def save() -> None:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            body = {
                "categories": [{"id": "text", "name": "Text", "match": {"extensions": ["txt"]}}]
            }
            await client.call("taxonomy.save", {"kb": kb, "taxonomy": body})
            await client.call("taxonomy.save", {"kb": kb, "status": "validated"})

    asyncio.run(save())


def test_a_plan_waits_for_the_user_and_runs_when_no_approval_is_asked(
    base: Path, tct_home: Path
) -> None:
    _taxonomy(base)  # it puts the default policy in force: `always` makes the plan wait
    update_user_config(TctHome(tct_home), {"approval": {"mode": "always"}})
    waiting = as_json("ventilate", "--kb", str(base), code=3)
    assert waiting["error"]["data"]["plan_id"]
    assert not (base / "Text").exists()

    update_user_config(TctHome(tct_home), {"approval": {"mode": "never"}})
    output = tct("ventilate", "--kb", str(base)).output
    assert "applied" in output and (base / "Text").is_dir()
    assert "nothing to move" in tct("ventilate", "--kb", str(base)).output
    assert "uncalibrated" in tct("ventilate", "--kb", str(base), "--calibrate").output


def test_new_files_get_their_name_and_the_registers_are_completed(base: Path) -> None:
    async def convention() -> None:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            rules = {"naming": {"pattern": "{title}"}}
            wire = {"kb": kb, "policy": rules, "rationale": "names"}
            made = await client.call("policy.propose", wire)
            await client.call("policy.approve", {"kb": kb, "digest": made["digest"]})

    async def titled(path: str) -> None:
        async with make_client() as client:
            kb = (await client.open_kb(str(base)))["kb_id"]
            field = {"value": "A new note", "source": "human", "confidence": 1.0}
            wire = {"kb": kb, "doc": path, "fields": {"title": field}}
            await client.call("doc.set_metadata", wire)

    where = ("--kb", str(base))
    _taxonomy(base)
    asyncio.run(convention())
    tct("ventilate", *where)
    tct("export", "index", *where)
    put(base, "inbox/scan.txt", "a new file")
    tct("scan", *where)
    asyncio.run(titled("inbox/scan.txt"))
    said = tct("ventilate", *where).output
    [new] = base.rglob("A new note.txt")
    index = (base / ".tct/notes/registers/INDEX.md").read_text("utf-8")
    assert new.relative_to(base).as_posix() in index  # written after the move
    assert "INDEX.md: new or changed lines: 1" in said
    assert "new documents not analysed: 1." in said
