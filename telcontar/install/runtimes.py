"""The six runtimes ``tct install`` can configure, and where each keeps its MCP server entry.

**Formats verified by reading the vendors' documentation on 2026-12-07 (web search; no runtime
was run).** Treat each as a claim that the first real install on that runtime has to confirm (the
Gate G2 checklist lists them):

- Claude Code: user scope ``~/.claude.json``, top-level ``mcpServers``; entry ``type stdio``,
  ``command``, ``args``. Skills: ``~/.claude/skills/<name>/SKILL.md``. Running Claude Code rewrites
  ``~/.claude.json``: install while it is closed, or run it again afterwards.
- Claude Desktop: ``claude_desktop_config.json`` (macOS ``~/Library/Application Support/Claude``,
  Windows ``%APPDATA%\\Claude``, Linux ``~/.config/Claude``, the last one not documented), top-level
  ``mcpServers`` with ``command`` and ``args``. The Microsoft Store build reads
  ``%LOCALAPPDATA%\\Claude-Data\\claude_*`` (or its ``Packages`` copy) instead. No skills:
  Desktop takes them from the plugin or an upload.
- opencode: ``~/.config/opencode/opencode.json``. v2 (seen in the field, 2.4.3, 2026-12-08): the
  ``mcp.servers`` table, entry ``type local``, ``command`` as an array, ``enabled`` and
  ``protocol`` (without it, v2 refuses the connection). A file whose ``mcp`` object already holds
  v1 entries (no ``servers`` key) keeps the v1 shape: ``mcp.<name>`` and no ``protocol``.
  Skills: ``~/.config/opencode/skills/<name>/SKILL.md``.
- VS Code: user ``mcp.json`` (``Code/User/mcp.json``), top-level ``servers``, entry ``type stdio``.
  The file may hold comments (JSONC): then nothing is written and the entry is shown to paste. VS
  Code's newer docs prefer ``mcpServers`` in a portable file; recheck. No skills exported.
- Hermes Agent: ``~/.hermes/config.yaml``, ``mcp_servers`` mapping with ``command`` and ``args``;
  skills in ``~/.hermes/skills/<name>/SKILL.md``. YAML is edited as text (no YAML library): a
  marked block is appended when the file has no ``mcp_servers`` key; otherwise the entry is shown.
- Mistral Vibe: ``~/.vibe/config.toml``, array of tables ``[[mcp_servers]]`` with ``name``,
  ``transport = "stdio"``, ``command``, ``args``. The skills folder is not documented: nothing
  exported. Mistral Vibe Work is not reachable (remote MCP only).
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from telcontar.core.home import ENV_VAR, user_home

SERVER_NAME = "telcontar"
Format = Literal["json", "toml_vibe", "yaml_hermes"]


@dataclass(frozen=True)
class InstallEnv:
    """The places a runtime keeps its files. Tests build one over a temporary folder."""

    home: Path
    platform: str
    appdata: Path | None = None
    xdg_config: Path | None = None
    tct_home: str | None = None
    """``TCT_HOME`` when set: written into the server entry, since a runtime does not always pass
    its own environment to the servers it starts (gate G4: opencode read another home)."""

    @classmethod
    def from_os(cls) -> InstallEnv:
        appdata, xdg = os.environ.get("APPDATA"), os.environ.get("XDG_CONFIG_HOME")
        return cls(
            user_home(),
            sys.platform,
            Path(appdata) if appdata else None,
            Path(xdg) if xdg else None,
            os.environ.get(ENV_VAR) or None,
        )

    @property
    def config_home(self) -> Path:
        return self.xdg_config or self.home / ".config"

    @property
    def app_support(self) -> Path:
        if self.platform == "win32":
            return self.appdata or self.home / "AppData" / "Roaming"
        if self.platform == "darwin":
            return self.home / "Library" / "Application Support"
        return self.config_home


@dataclass(frozen=True)
class Runtime:
    id: str
    label: str
    fmt: Format
    config: Callable[[InstallEnv], Path]
    detect: Callable[[InstallEnv], Path]
    """A path whose existence, or a program on PATH named ``program``, shows the runtime is there."""
    program: str | None = None
    container: tuple[str, ...] = ()
    """JSON only: the keys to the object that holds the servers."""
    entry: Callable[[str], dict[str, Any]] | None = None
    old: Callable[[dict[str, Any]], bool] | None = None
    """JSON only: does this file use the older shape of the runtime? Then ``old_container`` and
    ``old_entry`` apply."""
    old_container: tuple[str, ...] = ()
    old_entry: Callable[[str], dict[str, Any]] | None = None
    skills: Callable[[InstallEnv], Path] | None = None
    env_key: str = "env"
    """JSON only: the key of the entry that holds the server's environment variables."""
    deny: tuple[str, ...] = ()
    deny_where: str = ""

    def shape(
        self, data: dict[str, Any]
    ) -> tuple[tuple[str, ...], Callable[[str], dict[str, Any]]]:
        """The container and the entry builder that suit this file's content."""
        assert self.entry is not None
        if self.old is not None and self.old_entry is not None and self.old(data):
            return self.old_container, self.old_entry
        return self.container, self.entry

    def containers(self) -> tuple[tuple[str, ...], ...]:
        """Every place telcontar's entry may be (the older shape too, or a file the user moved)."""
        return (self.container, self.old_container) if self.old_container else (self.container,)

    def detected(self, env: InstallEnv) -> bool:
        return self.detect(env).exists() or (
            self.program is not None and shutil.which(self.program) is not None
        )


def _stdio(command: str) -> dict[str, Any]:
    return {"type": "stdio", "command": command, "args": ["mcp"]}


def _plain(command: str) -> dict[str, Any]:
    return {"command": command, "args": ["mcp"]}


def _opencode_v1(command: str) -> dict[str, Any]:
    return {"type": "local", "command": [command, "mcp"], "enabled": True}


def _opencode(command: str) -> dict[str, Any]:
    return {**_opencode_v1(command), "protocol": "2026-07-28"}


def _claude_desktop_dir(env: InstallEnv) -> Path:
    """Where Claude Desktop reads its config. The Windows Store (MSIX) build keeps its data under
    ``%LOCALAPPDATA%`` and ignores ``%APPDATA%\\Claude`` (gate G4; anthropics/claude-code#26073)."""
    if env.platform == "win32":
        local = (env.appdata.parent if env.appdata else env.home / "AppData") / "Local"
        for found in [
            *sorted((local / "Claude-Data").glob("claude_*")),
            *sorted((local / "Packages").glob("Claude_*/LocalCache/Roaming/Claude")),
        ]:
            return found
    return env.app_support / "Claude"


def _opencode_is_v1(data: dict[str, Any]) -> bool:
    mcp = data.get("mcp")
    return (
        isinstance(mcp, dict)
        and "servers" not in mcp
        and any(isinstance(v, dict) and "command" in v for v in mcp.values())
    )


DENY_SHELL = ("rm", "rmdir", "del", "erase", "Remove-Item", "shred")

RUNTIMES: dict[str, Runtime] = {
    "claude-code": Runtime(
        "claude-code",
        "Claude Code",
        "json",
        config=lambda e: e.home / ".claude.json",
        detect=lambda e: e.home / ".claude",
        program="claude",
        container=("mcpServers",),
        entry=_stdio,
        skills=lambda e: e.home / ".claude" / "skills",
        deny=tuple(f"Bash({name}:*)" for name in DENY_SHELL),
        deny_where='"permissions": {"deny": [...]} in ~/.claude/settings.json',
    ),
    "claude-desktop": Runtime(
        "claude-desktop",
        "Claude Desktop",
        "json",
        config=lambda e: _claude_desktop_dir(e) / "claude_desktop_config.json",
        detect=_claude_desktop_dir,
        container=("mcpServers",),
        entry=_plain,
    ),
    "opencode": Runtime(
        "opencode",
        "opencode",
        "json",
        config=lambda e: e.config_home / "opencode" / "opencode.json",
        detect=lambda e: e.config_home / "opencode",
        program="opencode",
        container=("mcp", "servers"),
        entry=_opencode,
        old=_opencode_is_v1,
        old_container=("mcp",),
        old_entry=_opencode_v1,
        skills=lambda e: e.config_home / "opencode" / "skills",
        env_key="environment",
        deny=tuple(f"{name} *" for name in DENY_SHELL),
        deny_where='"permission": {"bash": {"<pattern>": "deny"}} in opencode.json',
    ),
    "vscode": Runtime(
        "vscode",
        "VS Code",
        "json",
        config=lambda e: e.app_support / "Code" / "User" / "mcp.json",
        detect=lambda e: e.app_support / "Code" / "User",
        program="code",
        container=("servers",),
        entry=_stdio,
    ),
    "hermes": Runtime(
        "hermes",
        "Hermes Agent",
        "yaml_hermes",
        config=lambda e: e.home / ".hermes" / "config.yaml",
        detect=lambda e: e.home / ".hermes",
        skills=lambda e: e.home / ".hermes" / "skills",
    ),
    "vibe": Runtime(
        "vibe",
        "Mistral Vibe",
        "toml_vibe",
        config=lambda e: e.home / ".vibe" / "config.toml",
        detect=lambda e: e.home / ".vibe",
    ),
}
