"""``tct ventilate``: it places, then applies only what needs no one."""

from __future__ import annotations

import asyncio
from pathlib import Path

from telcontar.cli.app import make_client
from telcontar.core.home import TctHome
from telcontar.core.userconfig import update_user_config
from tests.cli.test_cli_plan import as_json, base, tct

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
