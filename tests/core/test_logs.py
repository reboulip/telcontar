"""The log and its report (BL50): every internal error is there, no document is."""

import json
import logging
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from telcontar.core import logs
from telcontar.core.client import InProcessClient
from telcontar.core.commands import check as check_command
from telcontar.core.commands import logs as logs_command
from telcontar.core.errors import INTERNAL_HINT, ErrorCode, TctError
from telcontar.core.home import TctHome
from tests.support.scan import open_client, put, start

SECRET = "Zanzibar"


@pytest.fixture
def log_file(tct_home: Path) -> Iterator[Path]:
    """What the daemon sets up, for the time of a test."""
    path = TctHome(tct_home).log_file
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logs.LogFormatter())
    logger = logging.getLogger("telcontar")
    logger.addHandler(handler)
    yield path
    logger.removeHandler(handler)
    handler.close()


async def report(client: InProcessClient) -> dict[str, Any]:
    return await client.call("logs.report", {})


class Strict(BaseModel):
    count: int


def pydantic_error() -> Exception:
    try:
        Strict.model_validate({"count": SECRET})
    except ValidationError as exc:
        return exc
    raise AssertionError


async def test_the_report_names_the_error_and_no_document(
    tct_home: Path, log_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / f"Projet {SECRET}"
    put(root, f"{SECRET}.txt", SECRET)
    monkeypatch.setattr(logs_command, "user_home", lambda: Path(logs.__file__).parents[2])
    async with open_client(tct_home) as client:
        kb = await start(client, root)
        internal = TctError(ErrorCode.internal, f"the index failed: near '{SECRET}'")
        internal.__cause__ = sqlite3.OperationalError(f'syntax error near "{SECRET}"')
        for error in (
            OSError(5, "Input/output error", str(root / f"{SECRET}.txt")),
            pydantic_error(),
            KeyError(SECRET),
            internal,
        ):

            def fail(*_: Any, error: Exception = error, **__: Any) -> None:
                raise error.with_traceback(None)  # a raise adds its frames

            monkeypatch.setattr(check_command, "documents", fail)
            monkeypatch.setattr(check_command, "_convention", fail)
            monkeypatch.setattr(type(client.engine.resolve_kb(kb).history), "last", fail)
            for _ in range(2):
                with pytest.raises(TctError) as caught:
                    await client.call("kb.check", {"kb": kb})
                assert caught.value.code == ErrorCode.internal
        found = await report(client)
    text = found["text"]
    assert found["problems"] == 4  # each one once
    assert "command kb.check failed" in text and "check.py" in text
    for said in (
        "OSError: Input/output error (errno 5)",
        "ValidationError",
        "KeyError",
        "caused by",
    ):
        assert said in text
    whole = log_file.read_text(encoding="utf-8")
    assert SECRET not in text and SECRET not in whole
    assert str(Path(logs.__file__).parents[2]) not in text  # the home folder is ~
    assert found["url"].endswith("?template=report.yml") and SECRET not in json.dumps(found)


async def test_a_job_that_fails_inside_is_in_the_log(
    tct_home: Path, log_file: Path, tmp_path: Path
) -> None:
    async with open_client(tct_home) as client:
        kb = await start(client, tmp_path / "base") if (tmp_path / "base").mkdir() is None else ""

        def broken(_: Any) -> dict[str, Any]:
            raise TctError(ErrorCode.internal, "the file reader cannot run")

        client.engine.jobs.register("broken", broken)
        job = client.engine.jobs.start("broken", kb=kb)
        await client.job_wait(job.job_id, 10)
        text = (await report(client))["text"]
    assert "(broken) failed" in text and "the file reader cannot run" in text


async def test_what_an_older_version_wrote_is_never_offered(tct_home: Path) -> None:
    path = TctHome(tct_home).log_file
    path.parent.mkdir(parents=True)
    old = f"2026-01-01 10:00:00,000 12 ERROR telcontar.core.engine command x failed\n  {SECRET}\n"
    new = "2026-01-02 10:00:00,000 12 v9.9 {} telcontar.core.engine {}\n"
    (path.parent / "daemon.log.1").write_text(old + new.format("ERROR", "first"))
    path.write_text(old + new.format("INFO", "quiet") + new.format("ERROR", "second\n  frame"))
    async with open_client(tct_home) as client:
        found = await report(client)
    assert found["problems"] == 2 and SECRET not in found["text"]
    assert found["text"].index("first") < found["text"].index("second\n  frame")
    assert "quiet" not in found["text"]


async def test_a_long_log_keeps_the_newest_and_an_empty_one_says_so(tct_home: Path) -> None:
    path = TctHome(tct_home).log_file
    async with open_client(tct_home) as client:
        assert (await report(client))["problems"] == 0
        path.parent.mkdir(parents=True, exist_ok=True)
        line = "2026-01-02 10:00:00,000 1 v9 ERROR telcontar.x number {} " + "y" * 900 + "\n"
        path.write_text("".join(line.format(n) for n in range(200)))
        found = await report(client)
        assert "number 199" in found["text"] and "number 1 " not in found["text"]
        assert len(found["text"]) < 51_000
        ids = ("01MAZ8D7SCSWD14Q6W4B6CD31V", "01MAZ8D7SCSWD14Q6W4B6CD31W")
        jobs = "".join(
            line.replace("number {}", f"job {i} failed").replace("y" * 900, "") for i in ids
        )
        path.write_text(jobs + line.format("huge").replace("y" * 900, "y" * 90_000))
        found = await report(client)
        assert found["problems"] == 2 and ids[1] in found["text"]
        assert "number huge" in found["text"] and len(found["text"]) < 11_000
        with pytest.raises(TctError) as caught:
            await client.engine.call("logs.report", {}, actor="mcp:model")
    assert caught.value.code == ErrorCode.approval_required
    assert "/" not in INTERNAL_HINT and "\\" not in INTERNAL_HINT  # no path for the model
