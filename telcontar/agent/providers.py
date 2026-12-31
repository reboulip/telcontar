"""The embedded runtime's providers: the ``[providers.<id>]`` entries and their keys (AL3a).

A provider is any OpenAI-compatible endpoint (Azure OpenAI, Mammouth, OpenAI, a local server).
Its key lives in the OS keyring, one entry per provider id (``core/safety/keystore.py``); only
this package and the CLI may touch it. A key is read only to build the model client: it is never
returned, logged or put in an error.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from telcontar.core import machinepolicy
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.safety.keystore import PROVIDER_ID, KeyStore
from telcontar.core.userconfig import ProviderSettings, UserConfig

LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


def make_keystore() -> KeyStore:
    """The key store of this process. Tests replace this one function."""
    return KeyStore()


@dataclass(frozen=True)
class Provider:
    id: str
    settings: ProviderSettings

    @property
    def model(self) -> str:
        return self.settings.model or ""


def url_problem(url: str | None) -> str | None:
    """Why ``url`` cannot carry a key, or ``None``: https, or http to this machine only."""
    if not url:
        return "no base_url is set"
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname:
        return None
    if parsed.scheme == "http" and (parsed.hostname or "") in LOOPBACK:
        return None
    return "the base_url must be https (http only to this machine)"


def check_id(provider_id: str) -> str:
    if not PROVIDER_ID.match(provider_id):
        raise TctError(
            ErrorCode.invalid_argument,
            f"not a provider id: {provider_id!r}",
            "Use lower-case letters, digits, '-' and '_' (for example azure or mammouth).",
        )
    return provider_id


def unavailable(message: str, reason: str, hint: str, **data: Any) -> TctError:
    return TctError(ErrorCode.model_unavailable, message, hint, {"reason": reason, **data})


def resolve(config: UserConfig, provider_id: str | None = None) -> Provider:
    """The provider to use: ``provider_id``, else ``[runtime] provider``. Fails with
    ``model_unavailable`` and ``data.reason`` when it is not usable as configured, and with
    ``policy_locked`` when the machine policy does not allow its host or model."""
    pid = provider_id or config.runtime.provider
    if not pid:
        raise unavailable(
            "no provider is set for the embedded runtime",
            "no_provider",
            "Run `tct setup`, or set [runtime] provider in config.toml.",
        )
    settings = config.providers.get(pid)
    if settings is None:
        raise unavailable(
            f"there is no [providers.{pid}] entry",
            "unknown_provider",
            "Add the provider with `tct setup` or the app settings.",
            provider=pid,
        )
    if problem := url_problem(settings.base_url):
        raise unavailable(
            f"provider {pid}: {problem}", "bad_base_url", "Fix it in config.toml.", provider=pid
        )
    if not settings.model:
        raise unavailable(
            f"provider {pid} names no model", "no_model", "Set its model.", provider=pid
        )
    machinepolicy.check_provider(settings.base_url, settings.model)  # one set before the policy
    return Provider(pid, settings)


def api_key(provider_id: str, store: KeyStore | None = None) -> str:
    """The provider's key from the OS keyring. ``keyring_unavailable`` when there is no keyring."""
    secret = (store or make_keystore()).get(check_id(provider_id))
    if secret is None:
        raise unavailable(
            f"no key is stored for provider {provider_id}",
            "no_key",
            "Store it with `tct setup` or in the app settings.",
            provider=provider_id,
        )
    return secret


def set_key(provider_id: str, secret: str, store: KeyStore | None = None) -> None:
    (store or make_keystore()).set(check_id(provider_id), secret)


def delete_key(provider_id: str, store: KeyStore | None = None) -> None:
    """Take the key out of the keyring, if there is one. An id written by hand that no key can have
    (``[providers.Azure]``) has none to take out."""
    if PROVIDER_ID.match(provider_id):
        (store or make_keystore()).delete(provider_id)


def listing(config: UserConfig, store: KeyStore | None = None) -> list[dict[str, Any]]:
    """Every configured provider, with whether a key is stored (``None``: the keyring cannot
    tell). Never the key itself."""
    store = store or make_keystore()
    rows = []
    for pid, settings in sorted(config.providers.items()):
        try:
            has_key: bool | None = store.has(check_id(pid))
        except TctError:
            has_key = None
        rows.append(
            {
                "id": pid,
                "base_url": settings.base_url,
                "model": settings.model,
                "api": settings.api,
                "api_version": settings.api_version,
                "price_input_per_m": settings.price_input_per_m,
                "price_output_per_m": settings.price_output_per_m,
                "has_key": has_key,
                "active": pid == config.runtime.provider,
            }
        )
    return rows
