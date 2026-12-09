"""User settings: ``<TCT_HOME>/config.toml``.

Phase 29 types only the keys it needs. The other tables (``routing``, ``runtime``, providers,
approval mode) stay as raw data until the phase that owns them types them. A missing file gives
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


class ApprovalSettings(BaseModel):
    """``[approval]`` in ``config.toml``: when a plan needs a person's approval (``core/approval.py``).
    Read from this file only: no environment variable and no tool argument can change it."""

    model_config = ConfigDict(extra="allow")

    mode: ApprovalMode = "always"


class EgressSettings(BaseModel):
    """``[egress]`` in ``config.toml``: which runtimes may receive document text (DEP-03)."""

    model_config = ConfigDict(extra="allow")

    mode: Literal["allowed", "local_only"] = "allowed"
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


def update_user_config(home: TctHome, changes: dict[str, Any]) -> None:
    """Merge ``changes`` into ``config.toml`` (tables merge key by key; the other keys, their
    comments and their order stay) and write it atomically. A broken file fails closed."""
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
        if isinstance(value, dict):
            if key not in table:
                table[key] = tomlkit.table()
            _merge_into(table[key], value)
        else:
            table[key] = value


def load_user_config(home: TctHome) -> UserConfig:
    """Read ``config.toml`` under ``home``. A missing file gives the defaults."""
    path = home.config_file
    if not path.is_file():
        return UserConfig()
    data = read_toml(path)
    try:
        return UserConfig.model_validate(data)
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
