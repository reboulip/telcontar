"""The model client of the embedded runtime: any OpenAI-compatible endpoint, through Chat
Completions (the default) or the Responses API (G0 point 1), with the 1.x ``reasoning_effort``
retry ladder ported from ``host/llm.py`` (through POC-4).

Imported only when the runtime runs: ``pydantic_ai`` and ``openai`` stay out of ``tct mcp`` and
``tct --version``.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, cast

from pydantic_ai.exceptions import ModelAPIError, UserError
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.azure import AzureProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext

from telcontar.agent.providers import Provider, unavailable

_OMIT = "<omit>"
_SETTING = "openai_reasoning_effort"


class ReasoningEffortCompat(WrapperModel):
    """A 400 about the reasoning effort downgrades once and stays downgraded: a rejection that
    mentions tools retries with ``"none"``; otherwise the parameter is left out. One way only."""

    def __init__(self, wrapped: Model, effort: str | None) -> None:
        super().__init__(wrapped)
        self.effort = effort
        self._override: str | None = None
        self.downgrades: list[tuple[str, str]] = []

    def _sent(self) -> str | None:
        if self._override == _OMIT:
            return None
        return self._override or self.effort or None

    def _with_effort(self, settings: ModelSettings | None) -> ModelSettings:
        merged: dict[str, Any] = dict(settings or {})
        merged.pop(_SETTING, None)
        if sent := self._sent():
            merged[_SETTING] = sent
        return cast(ModelSettings, merged)

    def _downgrade(self, exc: ModelAPIError, sent: str | None, has_tools: bool) -> bool:
        text = f"{exc} {getattr(exc, 'body', '')}".lower()
        # Chat Completions names `reasoning_effort`, the Responses API `reasoning.effort`.
        if "reasoning_effort" not in text and "reasoning.effort" not in text:
            return False
        if has_tools and "tool" in text and sent != "none":
            self._override = "none"
        elif sent is not None:
            self._override = _OMIT
        else:
            return False
        self.downgrades.append((sent or "unset", self._sent() or "omitted"))
        return True

    @staticmethod
    def _has_tools(params: ModelRequestParameters) -> bool:
        return bool(params.function_tools or params.output_tools)

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        while True:
            sent = self._sent()
            try:
                return await super().request(
                    messages, self._with_effort(model_settings), model_request_parameters
                )
            except ModelAPIError as exc:
                if not self._downgrade(exc, sent, self._has_tools(model_request_parameters)):
                    raise

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        async with AsyncExitStack() as stack:
            while True:
                sent = self._sent()
                try:  # the 400 arrives on entering, before any token is yielded
                    stream = await stack.enter_async_context(
                        super().request_stream(
                            messages,
                            self._with_effort(model_settings),
                            model_request_parameters,
                            run_context,
                        )
                    )
                    break
                except ModelAPIError as exc:
                    if not self._downgrade(exc, sent, self._has_tools(model_request_parameters)):
                        raise
            yield stream


def build_model(
    provider: Provider, api_key: str, reasoning_effort: str | None = None
) -> ReasoningEffortCompat:
    """The model for ``provider`` (resolved and checked by ``providers.resolve``). The endpoint
    and the key are always passed: with ``None`` the SDK would read them from the environment."""
    settings = provider.settings
    if not settings.base_url or not api_key or not settings.model:
        raise ValueError("base_url, api_key and model are required")
    client: Any
    if settings.api_version:
        try:
            client = AzureProvider(
                azure_endpoint=settings.base_url, api_version=settings.api_version, api_key=api_key
            )
        except UserError as exc:  # e.g. an api_version on an Azure /v1 endpoint, which refuses it
            raise unavailable(
                f"provider {provider.id}: {exc}",
                "bad_config",
                "Fix it in config.toml.",
                provider=provider.id,
            ) from None
    else:
        client = OpenAIProvider(base_url=settings.base_url, api_key=api_key)
    # Pydantic AI refuses "tools while reasoning is on" for some model names before sending
    # anything, so the ladder never sees it. The endpoint decides, not a name list.
    profile = OpenAIModelProfile(openai_chat_function_tools_require_reasoning_off=False)
    kind = OpenAIResponsesModel if settings.api == "responses" else OpenAIChatModel
    return ReasoningEffortCompat(
        kind(settings.model, provider=client, profile=profile), reasoning_effort
    )


async def check(model: ReasoningEffortCompat, provider_id: str) -> str | None:
    """One short request: are the endpoint, the key and the model usable? Returns the reasoning
    effort the endpoint accepted (``None``: none sent). Fails with ``model_unavailable``."""
    from pydantic_ai.direct import model_request
    from pydantic_ai.exceptions import (
        ModelAuthenticationError,
        ModelConnectionError,
        ModelNotFoundError,
        UnexpectedModelBehavior,
    )
    from pydantic_ai.messages import ModelRequest

    prompt = [ModelRequest.user_text_prompt("Reply with OK.")]
    try:
        await model_request(model, prompt, model_settings={"max_tokens": 16, "timeout": 30})
    except UnexpectedModelBehavior:
        pass  # it answered, oddly (a reasoning model may spend 16 tokens thinking): reachable
    except ModelAPIError as exc:
        reason = (
            "bad_key"
            if isinstance(exc, ModelAuthenticationError)
            else "unknown_model"
            if isinstance(exc, ModelNotFoundError)
            else "unreachable"
            if isinstance(exc, ModelConnectionError)
            else "refused"
        )
        raise unavailable(
            f"provider {provider_id} did not answer: {type(exc).__name__}",
            reason,
            "Check the base URL, the model name and the key.",
            provider=provider_id,
        ) from None
    return model._sent()  # pyright: ignore[reportPrivateUsage]
