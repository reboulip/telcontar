"""User settings: ``<TCT_HOME>/config.toml``.

Phase 29 types only the keys it needs. The other tables (``routing``, ``runtime``, providers,
approval mode) stay as raw data until the phase that owns them types them. A missing file gives
the defaults and is never created by a read. A broken file fails closed with ``config_invalid``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome
from telcontar.core.tomlfile import read_toml

Language = Literal["en", "fr", "de"]


class UserConfig(BaseModel):
    """The user settings. Unknown keys are kept, so a newer file still loads."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    schema_version: int = Field(default=1, alias="schema", ge=1)
    language: Language | None = None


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
