"""The secret store: per-provider entries, a read-only 1.x entry, fail-closed, no leaks."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import keyring
import pytest

import telcontar
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.safety.keystore import (
    LEGACY_SERVICE,
    LEGACY_USERNAME,
    KeyStore,
    _refuse_legacy,
)
from tests.support.keyring import FailingKeyring, InMemoryKeyring

SECRET = "sk-test-0123456789"
PACKAGE_DIR = Path(telcontar.__file__).parent


@pytest.fixture(autouse=True)
def _no_real_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever a test does, the real OS credential store is never reached."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a test reached the real OS keyring")

    for name in ("get_password", "set_password", "delete_password", "get_keyring"):
        monkeypatch.setattr(keyring, name, refuse)


def test_a_key_is_stored_under_its_own_service() -> None:
    backend = InMemoryKeyring()
    store = KeyStore(backend)
    store.set("openai", SECRET)
    assert backend.entries == {("telcontar.provider.openai", "api_key"): SECRET}
    assert store.get("openai") == SECRET
    assert store.has("openai")


def test_providers_never_share_or_move_an_entry() -> None:
    backend = InMemoryKeyring()
    store = KeyStore(backend)
    store.set("openai", "one")
    store.set("azure-prod", "two")
    assert store.get("openai") == "one" and store.get("azure-prod") == "two"
    assert len(backend.entries) == 2


def test_an_unknown_provider_has_no_key() -> None:
    store = KeyStore(InMemoryKeyring())
    assert store.get("nobody") is None
    assert not store.has("nobody")


@pytest.mark.parametrize("secret", ["", "   ", "\n\t"])
def test_a_blank_secret_is_refused(secret: str) -> None:
    backend = InMemoryKeyring()
    with pytest.raises(TctError) as caught:
        KeyStore(backend).set("openai", secret)
    assert caught.value.code == ErrorCode.invalid_argument
    assert backend.entries == {}


@pytest.mark.parametrize(
    "provider", ["OpenAI", "a/b", "", "x" * 64, "-lead", "has space", "telcontar.provider.x"]
)
def test_a_provider_id_is_validated(provider: str) -> None:
    store = KeyStore(InMemoryKeyring())
    for action in (store.get, store.has, store.delete):
        with pytest.raises(TctError) as caught:
            action(provider)
        assert caught.value.code == ErrorCode.invalid_argument
    with pytest.raises(TctError):
        store.set(provider, SECRET)


def test_delete_removes_only_telcontars_own_entry() -> None:
    backend = InMemoryKeyring({("telcontar", "llm_api_key"): "legacy"})
    store = KeyStore(backend)
    store.set("openai", SECRET)
    assert store.delete("openai") is True
    assert store.get("openai") is None
    assert store.delete("openai") is False  # nothing left to remove
    assert backend.entries == {("telcontar", "llm_api_key"): "legacy"}


def test_the_1x_entry_is_read_but_never_written() -> None:
    backend = InMemoryKeyring({("telcontar", "llm_api_key"): "legacy-key"})
    store = KeyStore(backend)
    assert store.read_legacy_1x() == "legacy-key"
    store.set("openai", store.read_legacy_1x() or "")  # the migration: copy, don't move
    assert backend.entries[("telcontar", "llm_api_key")] == "legacy-key"
    assert backend.writes() == [("set", "telcontar.provider.openai", "api_key")]


def test_no_legacy_entry_reads_as_none() -> None:
    assert KeyStore(InMemoryKeyring()).read_legacy_1x() is None


def test_the_legacy_pair_is_refused_even_by_accident() -> None:
    with pytest.raises(TctError) as caught:
        _refuse_legacy(LEGACY_SERVICE, LEGACY_USERNAME)
    assert caught.value.code == ErrorCode.internal
    _refuse_legacy("telcontar.provider.openai", "api_key")  # a 2.x entry is fine


def test_every_backend_failure_is_keyring_unavailable_and_never_repeats_the_secret() -> None:
    store = KeyStore(FailingKeyring())
    calls = [
        lambda: store.get("openai"),
        lambda: store.has("openai"),
        lambda: store.set("openai", SECRET),
        lambda: store.delete("openai"),
        lambda: store.read_legacy_1x(),
    ]
    for call in calls:
        with pytest.raises(TctError) as caught:
            call()
        error = caught.value
        assert error.code == ErrorCode.keyring_unavailable
        assert SECRET not in error.message + error.hint + repr(error)
        assert error.__cause__ is None


def test_repr_shows_nothing() -> None:
    assert SECRET not in repr(KeyStore(InMemoryKeyring({("s", "u"): SECRET})))


def test_the_default_backend_is_the_keyring_module_resolved_lazily(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = InMemoryKeyring()
    monkeypatch.setattr(keyring, "set_password", backend.set_password)
    monkeypatch.setattr(keyring, "get_password", backend.get_password)
    store = KeyStore()  # no backend given: built before anything is patched
    store.set("local", SECRET)
    assert store.get("local") == SECRET
    assert ("telcontar.provider.local", "api_key") in backend.entries


def test_importing_the_safety_package_does_not_import_keyring() -> None:
    code = (
        "import sys\n"
        "import telcontar.core.safety\n"
        "assert 'keyring' not in sys.modules, 'keyring was imported eagerly'\n"
        "import telcontar.core.safety.keystore\n"
        "assert 'keyring' not in sys.modules, 'the keystore imports keyring at import time'\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


ALLOWED_TO_USE_KEYRING = ("core/safety/keystore.py", "agent/", "cli/")


def _touches_keyring(tree: ast.Module) -> bool:
    for node in ast.walk(tree):  # walks function bodies too: the keystore imports lazily
        if isinstance(node, ast.Import):
            if any(alias.name.split(".")[0] == "keyring" for alias in node.names):
                return True
            if any(alias.name == "telcontar.core.safety.keystore" for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.split(".")[0] == "keyring":
                return True
            if node.module == "telcontar.core.safety.keystore":
                return True
            if node.module == "telcontar.core.safety" and any(
                alias.name == "keystore" for alias in node.names
            ):
                return True
    return False


def test_only_the_keystore_the_agent_and_the_cli_touch_the_keyring() -> None:
    offenders = [
        name
        for name, path in (
            (p.relative_to(PACKAGE_DIR).as_posix(), p) for p in PACKAGE_DIR.rglob("*.py")
        )
        if not name.startswith(ALLOWED_TO_USE_KEYRING[1:])
        and name != ALLOWED_TO_USE_KEYRING[0]
        and _touches_keyring(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert offenders == []


def test_the_keyring_rule_detects_each_import_form() -> None:
    forms = [
        "import keyring",
        "import keyring.errors",
        "from keyring import get_password",
        "import telcontar.core.safety.keystore",
        "from telcontar.core.safety.keystore import KeyStore",
        "from telcontar.core.safety import keystore",
        "def f():\n    import keyring\n",
    ]
    for source in forms:
        assert _touches_keyring(ast.parse(source)), source
    assert not _touches_keyring(ast.parse("from telcontar.core.safety import confine"))
