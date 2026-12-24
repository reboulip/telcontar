"""The command registry: declaration, discovery, duplicates, pagination models."""

from __future__ import annotations

import re
import subprocess
import sys
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from telcontar.core import commands
from telcontar.core.commands import Command, NoParams, Page, PageParams
from telcontar.core.context import CallContext
from tests.support.engine import registered


class _Out(BaseModel):
    ok: bool = True


def _handler(ctx: CallContext, params: Any) -> dict[str, Any]:
    """Do nothing, successfully."""
    return {}


def _other(ctx: CallContext, params: Any) -> dict[str, Any]:
    return {}


def _command(name: str = "test.noop", handler: Any = _handler) -> Command:
    return Command(name, handler, NoParams, _Out, read_only=True, needs_kb=False)


def test_discover_registers_the_job_commands() -> None:
    assert "job" in commands.discover()
    for name in ("job.status", "job.cancel"):
        found = commands.get(name)
        assert found is not None
        assert found.needs_kb is False
    status, cancel = commands.get("job.status"), commands.get("job.cancel")
    assert status is not None and status.read_only
    assert cancel is not None and not cancel.read_only


def test_discover_is_idempotent() -> None:
    assert commands.discover() == commands.discover()


def test_discover_only_happens_on_request() -> None:
    code = (
        "import telcontar.core.commands as c\n"
        "assert c.get('job.status') is None, 'imported too early'\n"
        "c.discover()\n"
        "assert c.get('job.status') is not None\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_the_decorator_registers_and_unregister_removes() -> None:
    @commands.command("test.decorated", params=NoParams, result=_Out, read_only=True)
    def decorated(ctx: CallContext, params: Any) -> dict[str, Any]:
        """Say hello."""
        return {}

    try:
        found = commands.get("test.decorated")
        assert found is not None and found.handler is decorated
        assert found.summary == "Say hello."
        assert found.needs_kb and not found.task_capable
    finally:
        commands.unregister("test.decorated")
    assert commands.get("test.decorated") is None


def test_a_different_handler_under_a_taken_name_is_refused() -> None:
    with registered(_command()):
        commands.register(_command())  # the same handler again is fine
        with pytest.raises(ValueError):
            commands.register(_command(handler=_other))


def test_every_registered_command_is_well_formed() -> None:
    commands.discover()
    for name, cmd in commands.all_commands().items():
        assert re.fullmatch(r"[a-z]+\.[a-z_]+", name), name
        assert issubclass(cmd.params, BaseModel) and issubclass(cmd.result, BaseModel)
        assert cmd.summary, f"{name} has no docstring"


def test_no_params_forbids_extra_keys() -> None:
    NoParams.model_validate({})
    with pytest.raises(ValidationError):
        NoParams.model_validate({"surprise": 1})


def test_page_params_bounds() -> None:
    assert PageParams().limit == 50
    assert PageParams(limit=500).limit == 500
    for bad in (0, 501):
        with pytest.raises(ValidationError):
            PageParams(limit=bad)
    with pytest.raises(ValidationError):
        PageParams.model_validate({"cursor": None, "limit": 5, "extra": 1})


def test_page_shape() -> None:
    page = Page[int](items=[1, 2])
    assert page.model_dump(mode="json") == {"items": [1, 2], "next_cursor": None}
