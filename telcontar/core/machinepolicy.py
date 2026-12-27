"""The machine policy (DEP-04, ADR-41): what an administrator imposes on every user of this machine.

Not the approval policy of MEC-21 (``core/policy.py``). Two sources, both written by an
administrator: the file ``policy.toml`` (``/etc/telcontar/`` on Linux, ``/Library/Application
Support/telcontar/`` on macOS, ``<ProgramData>\\telcontar\\`` on Windows) and, on Windows only, the
values of ``HKLM\\Software\\Policies\\telcontar`` (GPO, Intune). Per key the registry beats the
file. No environment variable, ``TCT_HOME`` or ``platformdirs`` path can move either source.

The keys mirror ``config.toml``, plus ``schema`` and ``[allow]``:

- floors, the stricter value wins and a user may be stricter: ``approval.mode``, ``egress.mode``,
  ``sensitivity.*``;
- pins, the machine value replaces the user's: ``egress.local_runtimes``, ``routing.<task>``,
  ``models.mirror``;
- allowlists: ``allow.provider_hosts`` (a host or ``*.domain``), ``allow.models``,
  ``allow.profiles``, ``allow.local_inference`` (false: every task is routed to the runtime and
  no model is downloaded), ``allow.updates`` (false: telcontar never looks for a newer release, for
  an organisation that deploys it).

``load_user_config`` applies the floors and pins, so every reader of the config sees the effective
values. The allowlists are checked where a provider, a profile or a download is chosen
(``policy_locked``). A file that an administrator does not own is ignored: a user can neither
impose nor break it. A trusted source that cannot be read, is broken, holds an unknown key or a
newer ``schema`` fails closed (``config_invalid``). Nothing is cached: each call reads again.

The registry is a flat list of values: each name is the dotted key (case-insensitive; after
``sensitivity.labels.`` comes the label name), ``REG_SZ`` or ``REG_EXPAND_SZ`` for a string (not
expanded), ``REG_DWORD`` 0 or 1 for a boolean, ``REG_MULTI_SZ`` for a list.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from telcontar.core import winregistry
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.tomlfile import read_toml
from telcontar.core.userconfig import (
    STRICTNESS,
    ApprovalSettings,
    EgressSettings,
    ModelSettings,
    PiiRules,
    RoutingSettings,
    SensitivityAction,
    SensitivitySettings,
    UserConfig,
)

logger = logging.getLogger(__name__)

SCHEMA = 1
REGISTRY_KEY = "Software\\Policies\\telcontar"
ADMIN_SIDS = frozenset({"S-1-5-18", "S-1-5-32-544"})  # SYSTEM, BUILTIN\Administrators
ACTIONS: tuple[SensitivityAction, ...] = ("allow", "mask", "block")  # least strict first
LABELS = "sensitivity.labels."
FREE = ("never", "allowed", "allow", False)
"""Floor values that hold nothing back: not listed as locked."""
ASK = "Ask your administrator to fix the machine policy."
DECIDED = "Your administrator decides this in the machine policy."

_FORBID = ConfigDict(extra="forbid")


class _Approval(ApprovalSettings):
    model_config = _FORBID


class _Egress(EgressSettings):
    model_config = _FORBID


class _Pii(PiiRules):
    model_config = _FORBID


class _Sensitivity(SensitivitySettings):
    model_config = _FORBID
    pii: _Pii = Field(default_factory=_Pii)  # ty: ignore[incompatible-mutable-override]


class _Routing(RoutingSettings):
    model_config = _FORBID


class _Models(ModelSettings):
    model_config = _FORBID


class _Allow(BaseModel):
    model_config = _FORBID

    provider_hosts: list[str] | None = None
    models: list[str] | None = None
    profiles: list[str] | None = None
    local_inference: bool = True
    updates: bool = True


class _Rules(BaseModel):
    """Checks the types and refuses an unknown key; only the keys a source sets are kept."""

    model_config = _FORBID

    schema_version: int = Field(default=SCHEMA, alias="schema")
    approval: _Approval = Field(default_factory=_Approval)
    egress: _Egress = Field(default_factory=_Egress)
    sensitivity: _Sensitivity = Field(default_factory=_Sensitivity)
    routing: _Routing = Field(default_factory=_Routing)
    models: _Models = Field(default_factory=_Models)
    allow: _Allow = Field(default_factory=_Allow)


@dataclass(frozen=True)
class MachinePolicy:
    rules: dict[str, Any]
    """Dotted key (``approval.mode``, ``sensitivity.labels.<name>``) to its value."""
    sources: dict[str, str]
    """Dotted key to ``registry`` or the file's path."""
    note: str | None
    """One line for ``settings.get``: the sources in force, or why the file was ignored."""

    def locked(self) -> list[str]:
        """The settings a user cannot choose: every pin, and every floor that holds anything back."""
        keys = {
            key
            for key, value in self.rules.items()
            if key != "schema" and not key.startswith("allow.") and value not in FREE
        }
        if any(key.startswith("sensitivity.") for key in keys):
            keys.add("sensitivity.enabled")
        if self.rules.get("allow.local_inference") is False:
            keys.update(f"routing.{task}" for task in RoutingSettings.model_fields)
        if self.rules.get("allow.updates") is False:
            keys.add("updates.check")
        return sorted(keys)

    def refusal(self, setting: str, message: str, hint: str = DECIDED) -> TctError:
        """``policy_locked``: the setting refused and where the machine key comes from."""
        key = setting
        if setting.startswith("routing.") and self.rules.get("allow.local_inference") is False:
            key = "allow.local_inference"
        if setting == "updates.check":
            key = "allow.updates"
        source = self.sources.get(key)
        return TctError(
            ErrorCode.policy_locked, message, hint, {"setting": setting, "source": source}
        )


def policy_file() -> Path:
    """Where the machine file is. Tests replace this one function."""
    if sys.platform == "win32":
        return program_data() / "telcontar" / "policy.toml"
    if sys.platform == "darwin":
        return Path("/Library/Application Support/telcontar/policy.toml")
    return Path("/etc/telcontar/policy.toml")


def machine_registry() -> winregistry.Registry | None:
    """HKLM itself: ``TCT_REGISTRY_ROOT`` is not read here, so a user cannot move the policy away.
    ``None`` off Windows. Tests replace this one function."""
    if sys.platform == "win32":
        return winregistry.WindowsRegistry(None)
    return None


def untrusted(path: Path) -> str | None:
    """Why an administrator may not be the author of ``path``, or ``None``. Windows: SYSTEM or
    Administrators owns the file and its folder (whoever created the folder could delete the
    file). POSIX: root owns the file and the folder and nobody else may write them. Tests replace
    this one function (or ``owner_sid`` on Windows).

    shortcut: the DACL is not walked; upgrade if an audit asks."""
    if sys.platform == "win32":
        if owner_sid(path) not in ADMIN_SIDS:
            return "is not owned by an administrator"
        return (
            None
            if owner_sid(path.parent) in ADMIN_SIDS
            else "sits in a folder an administrator does not own"
        )
    info = path.stat()
    if info.st_uid != 0:
        return "is not owned by an administrator"
    if info.st_mode & 0o022:
        return "may be written by other users"
    folder = path.parent.stat()
    if folder.st_uid != 0:
        return "sits in a folder an administrator does not own"
    writable = folder.st_mode & 0o022 and not folder.st_mode & 0o1000  # sticky: only owners delete
    return "sits in a folder other users may write" if writable else None


def load() -> MachinePolicy:
    """The machine policy in force now."""
    raw: dict[str, Any] = {}
    sources: dict[str, str] = {}
    ignored: list[str] = []
    path = policy_file()
    try:
        present = path.is_file()
    except OSError as exc:  # a folder the user may not enter
        raise _broken(str(path), str(exc)) from exc
    if present:
        try:
            reason = untrusted(path)
        except OSError as exc:
            reason = f"cannot be checked ({exc})"
        if reason:
            logger.warning("machine policy ignored: %s %s", path, reason)
            ignored.append(f"ignored: {path} {reason}")
        else:
            try:
                data = read_toml(path)
            except (TctError, OSError) as exc:
                raise _broken(str(path), str(exc)) from exc
            for key, value in _flatten(data).items():
                raw[key], sources[key] = value, str(path)
    registry = machine_registry()
    if registry is not None and registry.subkeys("HKLM", REGISTRY_KEY):
        # A GPO list written as subkeys would otherwise be dropped without a word.
        raise _broken("registry", "the key holds subkeys; write each setting as a value of the key")
    for name, value in _registry_values().items():
        if isinstance(value, winregistry.OtherKind):
            raise _broken("registry", f"{name}: not a REG_SZ, REG_MULTI_SZ or REG_DWORD value")
        raw[name.casefold()], sources[name.casefold()] = value, "registry"
    rules = _validated(raw, sources)
    note = "; ".join(sorted(set(sources.values())) + ignored)
    return MachinePolicy(rules, sources, note or None)


def stamp() -> object:
    """Changes when the policy may have changed: the file's times, size, mode and owner, and the registry
    values. The engine reloads the config when it changes, so a running daemon follows."""
    try:
        info = policy_file().stat()
        found: tuple[int, ...] | None = (
            info.st_mtime_ns,
            info.st_ctime_ns,
            info.st_size,
            info.st_mode,
            info.st_uid,
        )
    except OSError:
        found = None
    registry = machine_registry()
    changed = (
        (registry.last_write("HKLM", REGISTRY_KEY), registry.subkeys("HKLM", REGISTRY_KEY))
        if registry is not None
        else None
    )
    return found, changed


def apply(config: UserConfig, policy: MachinePolicy | None = None) -> UserConfig:
    """``config`` with the machine's floors and pins (a copy; ``config`` stays as it was)."""
    rules = (policy if policy is not None else load()).rules
    if not rules:
        return config
    result = config.model_copy(deep=True)
    mode = rules.get("approval.mode")
    if mode and STRICTNESS[mode] > STRICTNESS[result.approval.mode]:
        result.approval.mode = mode
    if rules.get("egress.mode") == "local_only":
        result.egress.mode = "local_only"
    if "egress.local_runtimes" in rules:
        result.egress.local_runtimes = list(rules["egress.local_runtimes"])
    if "models.mirror" in rules:
        result.models.mirror = rules["models.mirror"]
    for task in RoutingSettings.model_fields:
        if rules.get("allow.local_inference") is False:
            setattr(result.routing, task, "runtime")  # beats a routing pin
        elif f"routing.{task}" in rules:
            setattr(result.routing, task, rules[f"routing.{task}"])
    if rules.get("allow.updates") is False:
        result.updates.check = False
    cut = len("sensitivity.")
    _floor(
        result.sensitivity, {k[cut:]: v for k, v in rules.items() if k.startswith("sensitivity.")}
    )
    return result


def check_provider(base_url: str | None, model: str | None) -> None:
    """Refuse a provider endpoint or model outside the machine's allowlists (``policy_locked``)."""
    policy = load()
    hosts = policy.rules.get("allow.provider_hosts")
    host = (urlparse(base_url or "").hostname or "").casefold()
    if hosts is not None and not any(_host_matches(host, pattern) for pattern in hosts):
        raise policy.refusal(
            "allow.provider_hosts",
            f"the machine policy does not allow the provider host {host or base_url!r}",
            f"Allowed hosts: {', '.join(hosts) or 'none'}.",
        )
    models = policy.rules.get("allow.models")
    if models is not None and model and model not in models:
        raise policy.refusal(
            "allow.models",
            f"the machine policy does not allow the model {model!r}",
            f"Allowed models: {', '.join(models) or 'none'}.",
        )


def check_profile(profile: str | None) -> None:
    """Refuse a profile outside the machine's allowlist (``policy_locked``)."""
    policy = load()
    allowed = policy.rules.get("allow.profiles")
    if allowed is not None and profile not in allowed:
        raise policy.refusal(
            "allow.profiles",
            f"profile {profile!r} is not allowed by the machine policy",
            f"Allowed profiles: {', '.join(allowed) or 'none'}.",
        )


def check_local_inference() -> None:
    """Refuse a model download when the machine policy forbids local inference."""
    policy = load()
    if policy.rules.get("allow.local_inference") is False:
        raise policy.refusal(
            "allow.local_inference", "the machine policy does not allow local inference"
        )


def check_updates() -> None:
    """Refuse to look for a newer release when the machine policy forbids it."""
    policy = load()
    if policy.rules.get("allow.updates") is False:
        raise policy.refusal(
            "allow.updates", "the machine policy does not let telcontar look for updates"
        )


def _registry_values() -> dict[str, winregistry.Value]:
    registry = machine_registry()
    return registry.values("HKLM", REGISTRY_KEY) if registry is not None else {}


def _host_matches(host: str, pattern: str) -> bool:
    pattern = pattern.casefold()
    return host == pattern or (pattern.startswith("*.") and host.endswith(pattern[1:]))


def _stricter(user: SensitivityAction, machine: SensitivityAction | None) -> SensitivityAction:
    return machine if machine and ACTIONS.index(machine) > ACTIONS.index(user) else user


def _floor(rules: SensitivitySettings, machine: dict[str, Any]) -> None:
    """Floor each action of ``rules`` at the machine's: its value for the class or label, else
    its ``default``. Label names are compared case-insensitively, as ``doc.text`` does."""
    if not machine:
        return
    if any(value is not False for value in machine.values()):  # `enabled = false` alone: no floor
        rules.enabled = True
    user_default, default = rules.default, machine.get("default")
    rules.default = _stricter(user_default, default)
    for cls in PiiRules.model_fields:
        floor = machine.get(f"pii.{cls}") or default
        if floor:
            setattr(rules.pii, cls, _stricter(getattr(rules.pii, cls) or user_default, floor))
    user = {name.casefold(): action for name, action in rules.labels.items()}
    own = {
        key[len("labels.") :]: value for key, value in machine.items() if key.startswith("labels.")
    }
    rules.labels = {
        name: _stricter(user.get(name, user_default), own.get(name, default)) for name in user | own
    }


def _flatten(table: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in table.items():
        dotted = prefix + key.casefold()
        if isinstance(value, dict):
            flat |= _flatten(value, dotted + ".")
        else:
            flat[dotted] = value
    return flat


def _validated(raw: dict[str, Any], sources: dict[str, str]) -> dict[str, Any]:
    if raw.get("schema", SCHEMA) != SCHEMA:
        raise _broken(
            sources["schema"], f"schema {raw['schema']!r}: this telcontar reads schema {SCHEMA}"
        )
    tree: dict[str, Any] = {}
    for key, value in raw.items():
        parts = (
            ["sensitivity", "labels", key[len(LABELS) :]]
            if key.startswith(LABELS)
            else key.split(".")
        )
        node = tree
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise _broken(sources[key], f"{key} clashes with another key")
        node[parts[-1]] = value
    try:
        rules = _Rules.model_validate(tree)
    except ValidationError as exc:
        error = exc.errors(include_url=False, include_input=False, include_context=False)[0]
        key = ".".join(str(part) for part in error["loc"])
        source = sources.get(key) or next(
            (where for name, where in sources.items() if key.startswith(name + ".")), "?"
        )
        raise _broken(source, f"{key}: {error['msg']}") from None
    return _flatten(rules.model_dump(by_alias=True, exclude_unset=True))


def _broken(source: str, problem: str) -> TctError:
    where = f"HKLM\\{REGISTRY_KEY}" if source == "registry" else source
    return TctError(
        ErrorCode.config_invalid, f"the machine policy in {where} is invalid: {problem}", ASK
    )


if sys.platform == "win32":  # ctypes is imported on use: importing this module loads no Windows API

    def program_data() -> Path:
        """``C:\\ProgramData`` from the shell, never from ``%ProgramData%``, which a user can set."""
        import ctypes

        buffer = ctypes.create_unicode_buffer(260)  # MAX_PATH
        # CSIDL_COMMON_APPDATA = 0x23
        result = ctypes.WinDLL("shell32").SHGetFolderPathW(None, 0x23, None, 0, buffer)
        if result != 0:
            raise OSError(f"SHGetFolderPathW failed: {result:#x}")
        return Path(buffer.value)

    def owner_sid(path: Path) -> str:
        """The owner of ``path`` as a string SID (``S-1-5-32-544``). Tests replace this function."""
        import ctypes

        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32")
        owner, descriptor, text = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_wchar_p()
        # SE_FILE_OBJECT = 1, OWNER_SECURITY_INFORMATION = 1
        error = advapi.GetNamedSecurityInfoW(
            str(path), 1, 1, ctypes.byref(owner), None, None, None, ctypes.byref(descriptor)
        )
        if error:
            raise OSError(error, "GetNamedSecurityInfoW failed", str(path))
        try:
            if not advapi.ConvertSidToStringSidW(owner, ctypes.byref(text)):
                raise ctypes.WinError(ctypes.get_last_error())
            return str(text.value)
        finally:
            kernel.LocalFree(text)
            kernel.LocalFree(descriptor)
