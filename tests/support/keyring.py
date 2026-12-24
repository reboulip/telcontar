"""Keyring doubles for tests. A test never touches the real OS credential store.

``InMemoryKeyring`` keeps entries in a dict, records every call, and raises ``AssertionError`` if
anything tries to write or delete the 1.x entry (service ``telcontar``, user ``llm_api_key``):
2.x only ever *reads* that one. ``FailingKeyring`` simulates "no keyring available" and puts the
secret in its error text, to prove telcontar never repeats it.
"""

from __future__ import annotations

from keyring.errors import NoKeyringError, PasswordDeleteError

LEGACY_ENTRY = ("telcontar", "llm_api_key")


class InMemoryKeyring:
    def __init__(self, entries: dict[tuple[str, str], str] | None = None) -> None:
        self.entries: dict[tuple[str, str], str] = dict(entries or {})
        self.calls: list[tuple[str, str, str]] = []

    def get_password(self, service_name: str, username: str) -> str | None:
        self.calls.append(("get", service_name, username))
        return self.entries.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self._refuse_legacy("set", service_name, username)
        self.calls.append(("set", service_name, username))
        self.entries[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self._refuse_legacy("delete", service_name, username)
        self.calls.append(("delete", service_name, username))
        if (service_name, username) not in self.entries:
            raise PasswordDeleteError("Password not found")
        del self.entries[(service_name, username)]

    def writes(self) -> list[tuple[str, str, str]]:
        return [call for call in self.calls if call[0] != "get"]

    @staticmethod
    def _refuse_legacy(action: str, service_name: str, username: str) -> None:
        if (service_name, username) == LEGACY_ENTRY:
            raise AssertionError(f"2.x code tried to {action} the 1.x keyring entry")


class FailingKeyring:
    """Every call fails, and the error text contains the secret that was being stored."""

    def get_password(self, service_name: str, username: str) -> str | None:
        raise NoKeyringError("No recommended backend was available")

    def set_password(self, service_name: str, username: str, password: str) -> None:
        raise RuntimeError(f"cannot store {password}")

    def delete_password(self, service_name: str, username: str) -> None:
        raise NoKeyringError("No recommended backend was available")
