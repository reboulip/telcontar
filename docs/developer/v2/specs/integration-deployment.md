# Spec — Runtime integration and deployment

Covers INT-01–06, DEP-01, DEP-02, DEP-06, specification sections 8 and 9, Q-17, Q-18, Q-19,
ADR-20. Implemented in Phases 32 (`tct install`, plugin), 37 (setup wizard) and 38 (Windows,
signing, enterprise, supply chain, validation dossier).

## Runtime support (Q-19)

| Runtime | Support | CI coverage | Install target |
|---|---|---|---|
| Claude Code | official | scripted scenario + manual gate checklist | Claude plugin (marketplace) or `tct install claude-code` |
| Claude Desktop / Cowork | official | manual gate checklist | plugin, MCPB extension, managed config |
| VS Code + Copilot | official | manual gate checklist | `.vscode/mcp.json` / user `mcp.json` |
| opencode | official | scripted scenario (headless run) + checklist | `opencode.json` + skills folder |
| Hermes Agent | community | none | MCP config + `~/.hermes/skills` |
| Mistral Vibe Code | community | none | `~/.vibe/config.toml` (`mcp_servers`) + `.vibe/skills` |
| Mistral Vibe Work | not reachable (remote MCP only, admin-declared) | — | — |

Runtime capability facts (section 8 of the specification, read 2026-11-22) move fast; re-check
the [client matrix](https://modelcontextprotocol.io/extensions/client-matrix) at each gate.

## `tct install <runtime>` (INT-01, INT-04)

- Writes the runtime's MCP server entry (`command: tct`, `args: [mcp]`) and the skills, merging
  into existing config files (JSON/TOML preserving unknown keys and comments where the format
  allows), with a timestamped backup of each file it changes.
- Idempotent: a second run changes nothing. `tct uninstall <runtime>` removes exactly what install
  added (a manifest of written entries lives in the user data dir).
- Proposes **deny rules** for destructive shell commands inside the base where the runtime supports
  permission rules (Claude Code settings, opencode permissions): telcontar only guarantees what
  goes through it; a runtime shell can still delete.
- `tct install --list` detects installed runtimes.

## Claude plugin (INT-02)

A plugin folder (MCP server entry + skills + slash commands from the prompts), published in a
GitHub marketplace repository, reusable by companies in a private marketplace.

## Setup wizard (INT-06, Phase 37)

`tct setup` (CLI) or the app's first screen; each step optional and replayable:

1. language (APP-06);
2. runtime detection, then `tct install` on the runtimes the user ticks, with deny rules;
3. model access: existing runtime, or embedded runtime (provider + key into the keyring);
4. optional local inference: tier 0, hardware check, `tct models pull`;
5. first base: pick a directory, profile, discovery cost estimate;
6. final check: each connected runtime sees the server, local models answer, egress conforms.

Enterprise: an answer file (`tct setup --answers file.toml`) or the managed configuration pre-fills
or locks steps for a silent install.

## Delivering the engine (9.1, Q-17)

| Channel | For | Phase |
|---|---|---|
| PyPI via `uv tool install telcontar` (+ `[local]`) | technical users | unchanged, every release |
| Signed PyInstaller build (existing Windows workflow) | base of the packages below | 38 |
| MSIX (App Installer / Intune, no admin) — **first** | enterprise | 38, if POC-7 is green |
| MSI per machine (WiX) — if IT requires it | enterprise | after 2.0 unless a gate asks for it |
| winget manifest | both | 38 |
| Internal mirror (Artifactory, Nexus) | enterprise | documentation only |
| MCPB extension for Claude Desktop (`server.type = binary`) | Desktop users | 38 |

**Signing (ADR-20).** SignPath Foundation from GitHub Actions; Certum Open Source as fallback. The
SignPath application is a manual step by the maintainer, started in Phase 28 because admission
takes time.

## Windows right-click (9.3, Q-18)

Option A for 2.0: classic registry verbs under `HKCU\Software\Classes\Directory\shell` and
`Directory\Background\shell` (no admin; in Windows 11 under "Show more options"). Submenu
"Telcontar": Open dashboard · Discover this folder · Ventilate new files · Open in my agent.
`tct install explorer` / `tct uninstall explorer`. Option B (Windows 11 modern menu via
IExplorerCommand + package identity) after 2.0, once MSIX exists.

## Cyber validation (9.4)

- **DEP-01 supply chain**: signed binaries; CycloneDX SBOM attached to each release; build
  provenance attestations (already produced for the 1.x zip); dependencies locked by `uv.lock`;
  `pip-audit` in CI (fails on a known vulnerability without an accepted exception).
- **DEP-02 minimal surface**: no elevation, no system service, no network port beyond loopback
  (see [Daemon & CLI](daemon-cli.md)).
- **DEP-03, DEP-04, DEP-05**: see [Safety & policy](safety-policy.md).
- **DEP-06 validation dossier**: architecture, flows, data processed, threat model — extending
  [Security model](../../security-model.md) to 2.x — ready for an impact assessment. Written in
  Phase 38.

## Acceptance criteria

1. `tct install` then `tct uninstall` for each supported runtime leaves config files byte-identical
   to the original (golden files in tests).
2. A clean Windows 11 VM (manual, gate G5): the signed package installs without admin, the
   right-click submenu appears, `tct setup` completes, Claude Code sees the server.
3. Release CI publishes wheel, sdist, Windows build, SBOM and attestations; `pip-audit` is green.
