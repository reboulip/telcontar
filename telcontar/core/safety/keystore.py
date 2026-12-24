"""The secret store: model API keys live in the OS keyring, one entry per provider.

Entry names (G0 point 2, stored for good, visible in Windows Credential Manager):

- service ``telcontar.provider.<provider_id>``, username ``api_key``.

Each provider has its own service, so nothing is ever moved or overwritten between providers
(``WinVaultKeyring.set_password`` moves an existing credential that shares a service).

The 1.x entry (service ``telcontar``, username ``llm_api_key``) is **read only**: ``read_legacy_1x``
reads it for the one-time migration that copies it to a 2.x entry. Nothing here ever writes or
deletes it, and ``set`` and ``delete`` refuse that pair even by accident.

There is no plaintext fallback. With no OS keyring, every call raises ``keyring_unavailable``
(fail closed; the setup wizard of Phase 37 decides what to offer). A secret never appears in an
error message, a repr or a log line.

Only ``telcontar.agent`` and ``telcontar.cli`` may import this module (a test enforces it).
``keyring`` is imported lazily, so importing this module costs nothing at startup.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Protocol, TypeVar, cast

from telcontar.core.errors import ErrorCode, TctError

SERVICE_PREFIX = "telcontar.provider."
USERNAME = "api_key"
LEGACY_SERVICE = "telcontar"
LEGACY_USERNAME = "llm_api_key"
PROVIDER_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")

T = TypeVar("T")


class SecretBackend(Protocol):
    """The part of the ``keyring`` API this module uses (the ``keyring`` module satisfies it)."""

    def get_password(self, service_name: str, username: str) -> str | None: ...

    def set_password(self, service_name: str, username: str, password: str) -> None: ...

    def delete_password(self, service_name: str, username: str) -> None: ...


class KeyStore:
    """Read and write provider keys. Pass a ``backend`` in tests; ``None`` means the OS keyring."""

    def __init__(self, backend: SecretBackend | None = None) -> None:
        self._backend = backend

    def __repr__(self) -> str:
        return "KeyStore()"

    # -- the 2.x entries -------------------------------------------------------------------

    def get(self, provider_id: str) -> str | None:
        """The stored key, or ``None`` if there is none."""
        service = _service(provider_id)
        return self._call(lambda b: b.get_password(service, USERNAME)) or None

    def has(self, provider_id: str) -> bool:
        return self.get(provider_id) is not None

    def set(self, provider_id: str, secret: str) -> None:
        if not isinstance(secret, str) or not secret.strip():
            raise TctError(ErrorCode.invalid_argument, "the key is empty")
        service = _service(provider_id)
        _refuse_legacy(service, USERNAME)
        self._call(lambda b: b.set_password(service, USERNAME, secret))

    def delete(self, provider_id: str) -> bool:
        """Remove telcontar's own entry for a provider. Return False if there was none."""
        service = _service(provider_id)
        _refuse_legacy(service, USERNAME)
        try:
            self._call(lambda b: b.delete_password(service, USERNAME))
        except TctError as exc:
            if exc.data and exc.data.get("missing"):
                return False
            raise
        return True

    # -- the 1.x entry (read only) -------------------------------------------------------------

    def read_legacy_1x(self) -> str | None:
        """Read the 1.x key for the one-time migration. Never modifies or deletes it."""
        return self._call(lambda b: b.get_password(LEGACY_SERVICE, LEGACY_USERNAME)) or None

    # -- internals -----------------------------------------------------------------------------

    def _backend_object(self) -> SecretBackend:
        if self._backend is not None:
            return self._backend
        import keyring

        return cast(SecretBackend, keyring)

    def _call(self, action: Callable[[SecretBackend], T]) -> T:
        try:
            return action(self._backend_object())
        except TctError:
            raise
        except Exception as exc:
            if _is_missing_entry(exc):
                raise TctError(
                    ErrorCode.keyring_unavailable,
                    "there is no such entry in the OS credential store",
                    data={"missing": True},
                ) from None
            raise TctError(
                ErrorCode.keyring_unavailable,
                "the OS credential store is not available",
                "On Linux, install and unlock a keyring service (Secret Service or KWallet).",
            ) from None


def _service(provider_id: str) -> str:
    if not isinstance(provider_id, str) or not PROVIDER_ID.fullmatch(provider_id):
        raise TctError(
            ErrorCode.invalid_argument,
            "a provider id uses lower-case letters, digits, '-' and '_' (at most 63 characters)",
        )
    return SERVICE_PREFIX + provider_id


def _refuse_legacy(service: str, username: str) -> None:
    """Defence in depth: the naming already makes this impossible."""
    if (service, username) == (LEGACY_SERVICE, LEGACY_USERNAME):
        raise TctError(ErrorCode.internal, "the 1.x key entry is read-only")


def _is_missing_entry(exc: Exception) -> bool:
    try:
        from keyring.errors import PasswordDeleteError
    except ImportError:
        return False
    return isinstance(exc, PasswordDeleteError)
