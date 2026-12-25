"""User settings: ``<TCT_HOME>/config.toml``.

Each phase types the keys it owns (``runtime`` and ``providers``: the embedded runtime, Phase 37);
unknown tables stay as raw data. A missing file gives
the defaults and is never created by a read. A broken file fails closed with ``config_invalid``.
"""

from __future__ import annotations

from typing import Any, Literal

import tomlkit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.tomlfile import dump_toml_document, load_toml_document, read_toml

Language = Literal["en", "fr", "de"]


class DaemonSettings(BaseModel):
    """``[daemon]`` in ``config.toml``. Read by the daemon itself at start (a launch through WMI
    inherits no environment), so a setting here reaches it on every OS."""

    model_config = ConfigDict(extra="allow")

    idle_timeout: float = Field(default=900.0, gt=0)
    """Seconds without a client and without a job before the daemon stops."""

    watch: bool = True
    """Watch the open bases for file changes (``watchfiles``)."""

    watch_debounce: float = Field(default=2.0, gt=0)
    """Seconds of quiet that close a burst of file changes into one batch."""


ApprovalMode = Literal["always", "destructive_only", "never", "policy"]
STRICTNESS = {"always": 3, "destructive_only": 2, "policy": 1, "never": 0}


class ApprovalSettings(BaseModel):
    """``[approval]`` in ``config.toml``: when a plan needs a person's approval (``core/approval.py``).
    Read from this file only: no environment variable and no tool argument can change it. The user
    sets it in the file or in the app (``settings.save``)."""

    model_config = ConfigDict(extra="allow")

    mode: ApprovalMode = "policy"
    """ADR-40: with no policy in force it asks for every plan, like ``always``."""


EgressMode = Literal["allowed", "local_only"]


class EgressSettings(BaseModel):
    """``[egress]`` in ``config.toml``: which runtimes may receive document text (DEP-03)."""

    model_config = ConfigDict(extra="allow")

    mode: EgressMode = "allowed"
    """``local_only``: ``doc.text`` serves no text to an MCP runtime that is not declared local."""

    local_runtimes: list[str] = Field(default_factory=list)
    """Actor names (``mcp:<client>``) the user declares local. The client chooses its own name:
    listing it is a trust decision, not a proof."""


SensitivityAction = Literal["allow", "mask", "block"]


class PiiRules(BaseModel):
    """What to do with each class of personal data; an unset class uses ``[sensitivity] default``."""

    model_config = ConfigDict(extra="allow")

    email: SensitivityAction | None = None
    phone: SensitivityAction | None = None
    iban: SensitivityAction | None = None
    person: SensitivityAction | None = None


class SensitivitySettings(BaseModel):
    """``[sensitivity]`` in ``config.toml``: labels and personal data (MEC-16). Off by default."""

    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    default: SensitivityAction = "allow"
    labels: dict[str, SensitivityAction] = Field(default_factory=dict)
    """Purview label name (case-insensitive) to action; a label not listed uses ``default``."""

    pii: PiiRules = Field(default_factory=PiiRules)


Where = Literal["local", "runtime"]


class RoutingSettings(BaseModel):
    """``[routing]`` in ``config.toml``: where each task runs, set once, never per document
    (ADR-14). The defaults are the G0 choices: the tasks the tier-0 models do well run locally."""

    model_config = ConfigDict(extra="allow")

    entities: Where = "local"
    pii: Where = "local"
    ocr: Where = "local"
    """``runtime`` means that scanned pages are not read: no text recognition runs elsewhere."""
    pair_presort: Where = "local"
    prequalify: Where = "runtime"
    classify: Where = "runtime"
    summarise: Where = "runtime"
    extract_ku: Where = "runtime"


class ModelSettings(BaseModel):
    """``[models]`` in ``config.toml``: where ``tct models pull`` downloads from."""

    model_config = ConfigDict(extra="allow")

    mirror: str | None = None
    """Base URL of an internal mirror laid out like Hugging Face (``<mirror>/<repo>/resolve/<rev>/<file>``);
    ``file://`` works. Unset: huggingface.co."""


class GraphSettings(BaseModel):
    """``[graph]`` in ``config.toml``: which engine holds the knowledge graph (ADR-35)."""

    model_config = ConfigDict(extra="allow")

    engine: Literal["relate", "ladybug"] = "relate"
    """The graph is local and rebuildable, so changing this only costs one rebuild."""


class UpdateSettings(BaseModel):
    """``[updates]`` in ``config.toml``."""

    model_config = ConfigDict(extra="allow")

    check: bool = True
    """Ask GitHub for a newer release each time the app opens. The only network call that telcontar
    makes by itself; it sends nothing about the user."""


ProviderApi = Literal["chat_completions", "responses"]


class ProviderSettings(BaseModel):
    """``[providers.<id>]`` in ``config.toml``: an OpenAI-compatible endpoint the embedded runtime
    may call (AL3a). The key is never here: it lives in the OS keyring, one entry per provider id
    (``core/safety/keystore.py``)."""

    model_config = ConfigDict(extra="allow")

    base_url: str | None = None
    """Checked when the runtime uses it, so a half-written entry never breaks every command."""
    model: str | None = None
    api: ProviderApi = "chat_completions"
    """Chat Completions (the default) or the Responses API (G0 point 1)."""
    api_version: str | None = None
    """Azure OpenAI only: setting it selects the Azure client."""
    price_input_per_m: float | None = Field(default=None, ge=0)
    """The user's own price, per million input tokens: shown as theirs, never as a verified price."""
    price_output_per_m: float | None = Field(default=None, ge=0)


class RuntimeSettings(BaseModel):
    """``[runtime]`` in ``config.toml``: the embedded runtime (ADR-05). No provider: none."""

    model_config = ConfigDict(extra="allow")

    provider: str | None = None
    """The ``[providers.<id>]`` entry the embedded runtime uses."""
    reasoning_effort: str | None = None
    """Sent as ``reasoning_effort`` when set; dropped for good if the endpoint refuses it."""
    parallel: int = Field(default=4, ge=1, le=8)
    """How many documents a headless run works on at once. 1 = one after the other, for a local model
    or a strict rate limit. No screen: set it in the file."""


class UserConfig(BaseModel):
    """The user settings. Unknown keys are kept, so a newer file still loads."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    schema_version: int = Field(default=1, alias="schema", ge=1)
    language: Language | None = None
    daemon: DaemonSettings = Field(default_factory=DaemonSettings)
    approval: ApprovalSettings = Field(default_factory=ApprovalSettings)
    egress: EgressSettings = Field(default_factory=EgressSettings)
    sensitivity: SensitivitySettings = Field(default_factory=SensitivitySettings)
    routing: RoutingSettings = Field(default_factory=RoutingSettings)
    models: ModelSettings = Field(default_factory=ModelSettings)
    graph: GraphSettings = Field(default_factory=GraphSettings)
    runtime: RuntimeSettings = Field(default_factory=RuntimeSettings)
    updates: UpdateSettings = Field(default_factory=UpdateSettings)
    providers: dict[str, ProviderSettings] = Field(default_factory=dict)


def update_user_config(home: TctHome, changes: dict[str, Any]) -> None:
    """Merge ``changes`` into ``config.toml`` (tables merge key by key, a ``None`` value removes its
    key; the other keys, their comments and their order stay) and write it atomically. A broken file fails closed."""
    path = home.config_file
    document = (
        load_toml_document(path, error_code=ErrorCode.config_invalid)
        if path.is_file()
        else tomlkit.document()
    )
    _merge_into(document, changes)
    dump_toml_document(path, document)


def _merge_into(table: Any, changes: dict[str, Any]) -> None:
    for key, value in changes.items():
        if value is None:  # None removes the key
            table.pop(key, None)
        elif isinstance(value, dict):
            if key not in table:
                table[key] = tomlkit.table()
            _merge_into(table[key], value)
        else:
            table[key] = value


def load_user_config(home: TctHome) -> UserConfig:
    """Read ``config.toml`` under ``home`` with the machine policy applied (``core/machinepolicy.py``):
    every reader sees the effective values. A missing file gives the defaults."""
    from telcontar.core import machinepolicy  # it imports this module

    path = home.config_file
    if not path.is_file():
        return machinepolicy.apply(UserConfig())
    data = read_toml(path)
    try:
        return machinepolicy.apply(UserConfig.model_validate(data))
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors(include_url=False, include_input=False, include_context=False)
        )
        raise TctError(
            ErrorCode.config_invalid,
            f"config.toml is invalid: {problems}",
            f"Fix or delete {path}.",
        ) from exc
