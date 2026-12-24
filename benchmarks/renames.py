"""``uv run python -m benchmarks.renames [files]``: how long one large plan of renames takes, all in
one folder (the worst case for the search of taken names). ``ci-windows.yml`` runs it: at Gate G4,
``plan.apply`` took 15 minutes for 1707 moves on a Windows PC."""

from __future__ import annotations

import asyncio
import platform
import sys
import tempfile
import time
from pathlib import Path

from telcontar.core.client import InProcessClient
from telcontar.core.engine import Engine
from telcontar.core.home import TctHome
from telcontar.core.userconfig import UserConfig

FILES = 1700


async def measure(work: Path, files: int) -> dict[str, float]:
    root = work / "base"
    (root / "in").mkdir(parents=True)
    for n in range(files):
        (root / "in" / f"scan {n:05}.txt").write_text(f"document {n}", encoding="utf-8")
    config = UserConfig.model_validate({"approval": {"mode": "never"}})
    async with InProcessClient(engine=Engine(TctHome(work / "home"), config)) as client:
        kb = (await client.call("kb.init", {"path": str(root)}))["kb_id"]
        await client.open_kb(root)
        await client.job_wait((await client.call("kb.scan", {"kb": kb}))["job_id"], 600)
        made = await client.call("plan.create", {"kb": kb, "title": "names", "rationale": "names"})
        plan = {"kb": kb, "plan_id": made["plan_id"]}
        for first in range(0, files, 500):
            ops = [
                {"op": "rename", "path": f"in/scan {n:05}.txt", "new_name": f"2026 note {n}.txt"}
                for n in range(first, min(first + 500, files))
            ]
            await client.call("plan.add_ops", {**plan, "ops": ops})
        took = {}
        start = time.perf_counter()
        shown = await client.call("plan.preview", {**plan, "limit": 1})
        took["plan.preview"] = time.perf_counter() - start
        start = time.perf_counter()
        token = shown["confirm_token"]
        applied = await client.call("plan.apply", {**plan, "confirm_token": token})
        done = await client.job_wait(applied["job_id"], 3600)
        took["plan.apply"] = time.perf_counter() - start
        assert done["state"] == "succeeded", done["error"]
        assert len(list((root / "in").glob("2026 note *.txt"))) == files
        start = time.perf_counter()
        await client.call("plan.undo", plan)
        took["plan.undo"] = time.perf_counter() - start
    return took


def main() -> None:
    files = int(sys.argv[1]) if len(sys.argv) > 1 else FILES
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        took = asyncio.run(measure(Path(work), files))
    print(f"### {files} renames in one folder ({platform.system()} {platform.machine()})\n")
    for step, seconds in took.items():
        print(f"- `{step}`: {seconds:.1f} s")


if __name__ == "__main__":
    main()
