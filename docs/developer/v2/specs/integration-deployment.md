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
| PyInstaller build, unsigned (existing Windows workflow) | base of the packages below | 38 |
| MSI per user (WiX), unsigned, no admin — **first**; zip kept beside it | enterprise and desktop | 38 |
| MSIX (App Installer / Intune) | enterprise | backlog, with code signing |
| MSI per machine (WiX) — if IT requires it | enterprise | after 2.0 unless a gate asks for it |
| winget manifest (if winget accepts the unsigned package) | both | 38 |
| Internal mirror (Artifactory, Nexus) | enterprise | documentation only |
| MCPB extension for Claude Desktop (`server.type = binary`) | Desktop users | 38 |

**Signing (ADR-20, amended 2026-11-29).** Windows builds ship **unsigned**. SignPath Foundation
refused the application for now (the project is not yet adopted widely enough); signing is in
the roadmap backlog. Until then, a download is verified with its `.sha256` file and its build
provenance attestation, and SmartScreen can warn at first launch.

### SignPath setup checklist (backlog)

Kept for a later application. Where the steps below say AM3, read "the backlog signing item".

Done on 2026-11-28: eligibility checked against the
[SignPath Foundation conditions](https://signpath.org/terms) (OSI licence, no proprietary
component, maintained, already released as a Windows build, GitHub-hosted runners, MFA;
announce-system-changes and uninstall rules → see "Uninstall and system changes" above, AL5 and
AM7); the
"Code signing policy" section (mandatory sentence, roles, privacy statement) added to `README.md`
with a pointer from the installation page; after the refusal (2026-11-29) it was replaced by a short
"Code signing" note and a "Privacy" section, so a later application restores it. The maintainer files the form at
<https://signpath.org/apply> (form fields and response delay are not published).

Still to do, in order:

1. **AC10 (Phase 28)** — done: application filed, then refused for now (recorded 2026-11-29 in
   `poc/windows-packaging.md`). To resume, apply again when adoption has grown; the steps below
   apply only if that application is accepted.
2. **On acceptance** — SignPath provides an organization id, a project slug and a signing policy.
   Create a SignPath API token and store it as a GitHub Actions secret (`SIGNPATH_API_TOKEN`), plus
   `SIGNPATH_ORGANIZATION_ID` as a variable. Keep MFA on for GitHub and SignPath.
3. **AM3 (Phase 38) — workflow.** In `.github/workflows/windows-build.yml`: upload the unsigned
   build with `actions/upload-artifact` (its default output is a ZIP, so the SignPath artifact
   configuration's root is `<zip-file>`; or use `archive: false` with `skip-decompress: true`), then
   call `signpath/github-action-submit-signing-request@v3` with `api-token`, `organization-id`,
   `project-slug`, `signing-policy-slug`, `github-artifact-id`, `wait-for-completion: true` and an
   `output-artifact-directory`; attach the signed output to the release instead of the unsigned one.
   SignPath verifies the origin itself (workflow run, GitHub-hosted runner, artifact stored by the
   workflow) — reruns and self-hosted runners can be forbidden by its build policies.
4. **AM3 — artifact configuration.** Authenticode for the `.exe` files (and `.dll` of our own, if
   any); `.msix` when the MSIX package lands. Set and enforce metadata restrictions (product name =
   project name, as SignPath's conditions require). Only our binaries are signed; bundled upstream
   DLLs stay as they are.
5. **AM3 — approval.** Each signing request is approved manually by the approver (the
   maintainer) in SignPath, so a release waits for that approval.
6. **AM3 — MSIX.** The `Publisher` attribute of `AppxManifest.xml` must equal the subject of the
   SignPath Foundation certificate; take the exact subject string from the first signed artifact.
   The block-map hash algorithm must be SHA-256.
7. **After the first signed release** — restore the README's Code signing policy section, replace the "build is not code-signed" warning on the installation page,
   and add the Code signing policy pointer to the release notes (`gh release edit` or the release
   workflow), since the conditions ask for it on download/release pages too.

## Uninstall and system changes

The [SignPath Foundation conditions](https://signpath.org/terms) require end-user software to
announce the system changes it makes and to be uninstallable. Telcontar's rules:

- **Announce.** `tct setup`, `tct install <target>` and `tct models pull` list every change before
  making it (files and config entries written, registry verbs, scheduled tasks, downloads with
  sizes) and record each one in the install manifest (user data dir).
- **Uninstall per target.** `tct uninstall <runtime|explorer>` removes exactly what the manifest says
  that target added (Phase 32 for runtimes, Phase 38 for Explorer).
- **Uninstall everything (Phase 38, AM7).** `tct uninstall --all`: stops the daemon; removes every
  manifest entry (runtime MCP entries and skills, Explorer verbs, scheduled tasks); deletes the
  keyring entry; then asks whether to remove the local data dir (indexes, caches, models) and the
  user config — default keep. These are telcontar's own files, so removing them is not a breach of
  "never delete", which protects the user's documents.
- **Never touched by uninstall:** the user's documents, every base's `.tct/` folder (including the
  trash `.tct/bin/`), and the root `README.md` identity sheets. Uninstall prints how to remove a
  base's memory by hand.
- **Packages.** Every package format (MSIX, MSI, winget) has an entry in Windows "Apps". Files
  written outside the package's virtualised locations (runtime config files in the user profile,
  HKCU verbs) are not removed by Windows: the package's uninstall runs `tct uninstall --all
  --keep-data` where the format allows it (MSI custom action); for MSIX, which cannot run code at
  uninstall, the user docs and the app's settings screen tell the user to run "Remove integrations"
  first.
- **PyPI installs.** `tct uninstall --all`, then `uv tool uninstall telcontar`.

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
2. A clean Windows 11 VM (manual, gate G5): the unsigned package installs without admin, the
   right-click submenu appears, `tct setup` completes, Claude Code sees the server.
3. Release CI publishes wheel, sdist, Windows build, SBOM and attestations; `pip-audit` is green.
