"""The model client: Chat Completions, Responses and Azure, and the ``reasoning_effort`` ladder
ported from 1.x (``host/llm.py``) through POC-4, against the fake provider's 400s."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError, ModelRateLimitError

from telcontar.agent import model as model_module
from telcontar.agent.model import ReasoningEffortCompat, build_model, check
from telcontar.agent.providers import Provider
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.userconfig import ProviderSettings
from tests.agent.conftest import KEY
from tests.support.fake_llm import FINAL_TEXT, FakeLLM, script


def ping() -> str:
    """A tool, so that requests carry tools."""
    return "pong"


def model_on(fake: FakeLLM, effort: str | None, **settings: Any) -> ReasoningEffortCompat:
    url = fake.url.removesuffix("/v1") if settings.get("api_version") else fake.url
    entry = ProviderSettings(base_url=url, model="fake-model", **settings)
    return build_model(Provider("fake", entry), KEY, effort)


async def run(model: ReasoningEffortCompat, stream: bool = False) -> str:
    agent = Agent(model, tools=[ping])
    if stream:
        async with agent.run_stream("go") as result:
            return await result.get_output()
    return (await agent.run("go")).output


@pytest.mark.parametrize(
    ("reject", "effort", "sent", "downgrades"),
    [
        ("off", "high", ["high", "high"], []),
        ("param", "high", ["high", None, None], [("high", "omitted")]),
        ("tools", "high", ["high", "none", "none"], [("high", "none")]),
        (
            "always-tools",
            "high",
            ["high", "none", None, None],
            [("high", "none"), ("none", "omitted")],
        ),
        ("needs-none", None, [None, "none", "none"], [("unset", "none")]),
    ],
)
@pytest.mark.parametrize("stream", [False, True])
async def test_a_refused_effort_steps_down_once_and_stays_down(
    reject: str, effort: str | None, sent: list[str | None], downgrades: list[Any], stream: bool
) -> None:
    with FakeLLM(script(("ping", {})), reject=reject) as fake:
        model = model_on(fake, effort)
        assert (await run(model, stream)).strip() == FINAL_TEXT
    assert [r["reasoning_effort"] for r in fake.requests] == sent
    assert model.downgrades == downgrades


async def test_the_responses_api_steps_down_on_reasoning_effort_too() -> None:
    with FakeLLM(script(("ping", {})), reject="param") as fake:
        model = model_on(fake, "low", api="responses")
        assert await run(model) == FINAL_TEXT
    assert {r["path"] for r in fake.requests} == {"/v1/responses"}
    assert [r["reasoning_effort"] for r in fake.requests] == ["low", None, None]


async def test_an_api_version_selects_azure_with_its_key_header() -> None:
    with FakeLLM(script(), key=KEY) as fake:
        model = model_on(fake, None, api_version="2025-01-01")
        assert await run(model) == FINAL_TEXT
    (request,) = fake.requests
    assert request["api_key"] == KEY and "api-version=2025-01-01" in request["path"]


def test_another_error_is_not_a_reason_to_step_down() -> None:
    with FakeLLM() as fake:
        model = model_on(fake, "high")
    error = ModelHTTPError(400, "fake-model", {"error": {"message": "context too long"}})
    assert not model._downgrade(error, "high", has_tools=True)
    assert model._sent() == "high" and model.downgrades == []


def test_an_api_version_on_a_v1_endpoint_is_a_configuration_error() -> None:
    entry = ProviderSettings(
        base_url="https://a.openai.azure.com/openai/v1", model="m", api_version="1"
    )
    with pytest.raises(TctError) as caught:
        build_model(Provider("x", entry), KEY, None)
    assert caught.value.code == ErrorCode.model_unavailable
    assert caught.value.data["reason"] == "bad_config"


def test_the_endpoint_and_the_key_are_never_left_to_the_environment() -> None:
    with pytest.raises(ValueError):
        build_model(Provider("x", ProviderSettings(base_url="https://a", model="m")), "", None)
    with pytest.raises(ValueError):
        build_model(Provider("x", ProviderSettings(model="m")), KEY, None)


@pytest.mark.parametrize("stream", [False, True])
async def test_a_rate_limit_waits_as_asked_then_goes_on(
    monkeypatch: pytest.MonkeyPatch, stream: bool
) -> None:
    monkeypatch.setattr(model_module, "WAITS_S", (0.05, 0.1))
    with FakeLLM(script(("ping", {}))) as fake:
        fake.limited = ["1", None, None]
        model = model_on(fake, None)
        waits: list[float] = []
        model.on_wait = waits.append
        started = time.monotonic()
        assert (await run(model, stream)).strip() == FINAL_TEXT
    assert waits == [1, 0, 0.1, 0, 0.1, 0]  # the provider's delay, else a growing one
    assert time.monotonic() - started >= 1.2
    assert len(fake.requests) == 5  # the SDK adds no retry of its own


async def test_a_rate_limit_that_lasts_is_an_error_and_a_check_does_not_wait() -> None:
    with FakeLLM(script()) as fake:
        fake.limited = ["400", "1"]
        model = model_on(fake, None)
        with pytest.raises(ModelRateLimitError):  # more than a request may wait
            await run(model)
        with pytest.raises(TctError) as caught:
            await check(model, "fake")
    assert caught.value.data["reason"] == "rate_limited" and len(fake.requests) == 2


async def test_requests_that_share_a_model_wait_together_and_a_wait_can_be_stopped() -> None:
    with FakeLLM(script()) as fake:
        fake.limited = ["1"]
        model = model_on(fake, None)
        first = asyncio.create_task(run(model))
        while not fake.requests:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)
        assert await asyncio.gather(first, run(model)) == [FINAL_TEXT, FINAL_TEXT]
        assert len(fake.requests) == 3  # the second one did not try during the wait

        class Stop(Exception):
            pass

        def stop() -> None:
            raise Stop

        fake.limited, model.between = ["60"], stop
        with pytest.raises(Stop):
            await run(model)
