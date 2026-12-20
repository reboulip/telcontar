"""The engine: validation, base resolution, guards, error mapping, result dumping, shutdown."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from telcontar.core.commands import Command, NoParams
from telcontar.core.context import CallContext
from telcontar.core.engine import Engine
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import new_ulid
from tests.support.engine import FakeKb, registered


class _Echo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    times: int = 1


class _Out(BaseModel):
    value: str = "default"


class _Anything(BaseModel):
    value: Any = None


def _echo(ctx: CallContext, params: _Echo) -> dict[str, Any]:
    """Repeat the text."""
    return {"value": params.text * params.times}


def _read(ctx: CallContext, params: NoParams) -> _Out:
    """Read something."""
    return _Out(value=ctx.kb.kb_id if ctx.kb else "no-kb")


def _write(ctx: CallContext, params: NoParams) -> None:
    """Write something."""
    return None


def _explode(ctx: CallContext, params: NoParams) -> None:
    """Fail with an ordinary exception."""
    raise RuntimeError("secret document text")


def _refuse(ctx: CallContext, params: NoParams) -> None:
    """Fail with a structured error."""
    raise TctError(ErrorCode.budget_exceeded, "too expensive", "raise the cap", {"cap": 5})


def _bad_result(ctx: CallContext, params: NoParams) -> dict[str, Any]:
    """Return something that does not match the schema."""
    return {"value": ["not", "a", "string"]}


def _unserialisable(ctx: CallContext, params: NoParams) -> dict[str, Any]:
    """Return something JSON cannot carry."""
    return {"value": object()}


def _cmds() -> list[Command]:
    return [
        Command("test.echo", _echo, _Echo, _Out, read_only=True, needs_kb=False),
        Command("test.read", _read, NoParams, _Out, read_only=True),
        Command("test.write", _write, NoParams, _Out, read_only=False),
        Command("test.explode", _explode, NoParams, _Out, read_only=True, needs_kb=False),
        Command("test.refuse", _refuse, NoParams, _Out, read_only=True, needs_kb=False),
        Command("test.badresult", _bad_result, NoParams, _Out, read_only=True, needs_kb=False),
        Command(
            "test.object", _unserialisable, NoParams, _Anything, read_only=True, needs_kb=False
        ),
    ]


@pytest.fixture(autouse=True)
def _test_commands() -> Any:
    with registered(*_cmds()):
        yield


def _kb(tmp_path: Path, *, read_only: bool = False, name: str = "base") -> FakeKb:
    return FakeKb(new_ulid(), tmp_path / name, read_only=read_only)


async def test_unknown_method_is_not_supported(engine: Engine) -> None:
    with pytest.raises(TctError) as caught:
        await engine.call("nope.nothing")
    assert caught.value.code == ErrorCode.not_supported


async def test_a_command_runs_and_its_result_is_plain_json(engine: Engine) -> None:
    assert await engine.call("test.echo", {"text": "ab", "times": 2}) == {"value": "abab"}


async def test_invalid_arguments_are_reported_with_their_paths(engine: Engine) -> None:
    with pytest.raises(TctError) as caught:
        await engine.call("test.echo", {"times": "many"})
    error = caught.value
    assert error.code == ErrorCode.invalid_argument
    assert error.data is not None
    assert {item["path"] for item in error.data["errors"]} == {"text", "times"}
    assert "many" not in error.message  # the input value is never echoed


async def test_unknown_keys_are_refused(engine: Engine) -> None:
    with pytest.raises(TctError) as caught:
        await engine.call("test.echo", {"text": "a", "surprise": 1})
    assert caught.value.code == ErrorCode.invalid_argument


async def test_kb_is_refused_by_a_command_that_needs_none(engine: Engine, tmp_path: Path) -> None:
    engine.register_kb(_kb(tmp_path))
    with pytest.raises(TctError) as caught:
        await engine.call("test.echo", {"text": "a", "kb": "whatever"})
    assert caught.value.code == ErrorCode.invalid_argument


async def test_a_base_is_found_by_id_by_lower_case_id_and_by_root_path(
    engine: Engine, tmp_path: Path
) -> None:
    first, second = _kb(tmp_path, name="one"), _kb(tmp_path, name="two")
    engine.register_kb(first)
    engine.register_kb(second)
    assert (await engine.call("test.read", {"kb": first.kb_id}))["value"] == first.kb_id
    assert (await engine.call("test.read", {"kb": second.kb_id.lower()}))["value"] == second.kb_id
    by_path = await engine.call("test.read", {"kb": str(tmp_path / "two")})
    assert by_path["value"] == second.kb_id
    dotted = await engine.call("test.read", {"kb": str(tmp_path / "x" / ".." / "two")})
    assert dotted["value"] in {second.kb_id}  # normalised before comparing


async def test_a_single_open_base_is_the_default(engine: Engine, tmp_path: Path) -> None:
    only = _kb(tmp_path)
    engine.register_kb(only)
    assert (await engine.call("test.read"))["value"] == only.kb_id


@pytest.mark.parametrize("open_count", [0, 2])
async def test_no_default_when_zero_or_several_bases_are_open(
    engine: Engine, tmp_path: Path, open_count: int
) -> None:
    for index in range(open_count):
        engine.register_kb(_kb(tmp_path, name=f"b{index}"))
    with pytest.raises(TctError) as caught:
        await engine.call("test.read")
    assert caught.value.code == ErrorCode.kb_not_found
    assert "kb" in caught.value.hint


async def test_an_unknown_base_is_not_found(engine: Engine, tmp_path: Path) -> None:
    engine.register_kb(_kb(tmp_path))
    for ref in (new_ulid(), str(tmp_path / "elsewhere")):
        with pytest.raises(TctError) as caught:
            await engine.call("test.read", {"kb": ref})
        assert caught.value.code == ErrorCode.kb_not_found


async def test_registering_the_same_base_twice_keeps_the_first_handle(
    engine: Engine, tmp_path: Path
) -> None:
    first = _kb(tmp_path)
    twin = FakeKb(first.kb_id, first.root)
    assert engine.register_kb(first) is first
    assert engine.register_kb(twin) is first
    assert engine.open_kbs() == [first]


async def test_a_write_command_is_refused_on_a_read_only_base(
    engine: Engine, tmp_path: Path
) -> None:
    locked = _kb(tmp_path, read_only=True)
    engine.register_kb(locked)
    with pytest.raises(TctError) as caught:
        await engine.call("test.write", {"kb": locked.kb_id})
    assert caught.value.code == ErrorCode.kb_read_only
    assert (await engine.call("test.read", {"kb": locked.kb_id}))["value"] == locked.kb_id


async def test_a_structured_error_passes_through_untouched(engine: Engine) -> None:
    with pytest.raises(TctError) as caught:
        await engine.call("test.refuse")
    assert caught.value.to_dict() == {
        "code": "budget_exceeded",
        "message": "too expensive",
        "hint": "raise the cap",
        "data": {"cap": 5},
    }


async def test_an_ordinary_exception_becomes_internal_without_its_message(engine: Engine) -> None:
    with pytest.raises(TctError) as caught:
        await engine.call("test.explode")
    error = caught.value
    assert error.code == ErrorCode.internal
    assert "RuntimeError" in error.message and "secret" not in error.message
    assert isinstance(error.__cause__, RuntimeError)  # the traceback is kept for the log


async def test_none_becomes_the_default_result_and_a_model_is_dumped(
    engine: Engine, tmp_path: Path
) -> None:
    engine.register_kb(_kb(tmp_path))
    assert await engine.call("test.write") == {"value": "default"}


@pytest.mark.parametrize("method", ["test.badresult", "test.object"])
async def test_a_result_that_breaks_its_schema_is_an_internal_error(
    engine: Engine, method: str
) -> None:
    with pytest.raises(TctError) as caught:
        await engine.call(method)
    assert caught.value.code == ErrorCode.internal
    assert "schema" in caught.value.message or "serial" in caught.value.message


async def test_writes_to_one_base_never_overlap(engine: Engine, tmp_path: Path) -> None:
    kb = _kb(tmp_path)
    engine.register_kb(kb)
    state = {"inside": 0, "max": 0}
    guard = threading.Lock()

    def slow_write(ctx: CallContext, params: NoParams) -> None:
        """Hold the base for a moment."""
        with guard:
            state["inside"] += 1
            state["max"] = max(state["max"], state["inside"])
        time.sleep(0.03)
        with guard:
            state["inside"] -= 1

    slow = Command("test.slowwrite", slow_write, NoParams, _Out, read_only=False)
    with registered(slow):
        import asyncio

        await asyncio.gather(*(engine.call("test.slowwrite", {"kb": kb.kb_id}) for _ in range(4)))
    assert state["max"] == 1


async def test_close_stops_calls_and_closes_every_base(engine: Engine, tmp_path: Path) -> None:
    kb = _kb(tmp_path)
    engine.register_kb(kb)
    await engine.aclose()
    assert kb.closed
    assert engine.open_kbs() == []
    with pytest.raises(TctError) as caught:
        await engine.call("test.echo", {"text": "a"})
    assert caught.value.code == ErrorCode.internal
    await engine.aclose()  # a second close is harmless


async def test_the_config_is_read_again_once_another_process_changed_it(tmp_path: Path) -> None:
    from telcontar.core.home import TctHome
    from telcontar.core.userconfig import UserConfig, update_user_config

    home = TctHome(tmp_path / "home")
    engine = Engine(home)
    try:
        assert engine.config.language is None
        engine.config = UserConfig(language="de")  # set in the process: kept while the file stays
        assert engine.config.language == "de"
        update_user_config(home, {"language": "fr"})  # `tct setup` in another process
        assert engine.config.language == "fr"
    finally:
        await engine.aclose()


async def test_on_loop_from_a_closed_engine_loop_is_a_clean_error(engine: Engine) -> None:
    async def work() -> int:
        return 1

    dead = asyncio.new_event_loop()
    dead.close()
    engine.bind_loop(dead)
    pending = work()
    with pytest.raises(TctError) as caught:
        await engine.on_loop(pending)
    assert caught.value.code == ErrorCode.internal and "closed" in caught.value.message
    assert pending.cr_frame is None  # the coroutine was closed, never left to warn
