"""Helper process of ``test_windows.py``: it starts the daemon from inside a Job Object.

It prints its pid, waits for a line on stdin (the test puts it in a job meanwhile), connects to
the daemon (starting it) and prints what it learned. Run from the repository root with
``python -m tests.daemon.job_child``; ``TCT_HOME`` comes from the environment.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from telcontar.core.home import TctHome
from telcontar.daemon.client import DaemonClient


async def main() -> None:
    print(json.dumps({"pid": os.getpid()}), flush=True)
    sys.stdin.readline()
    async with DaemonClient(TctHome.from_env()) as client:
        info = await client.connect()
        print(json.dumps({**info, "launched": client.launched}), flush=True)
        await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
