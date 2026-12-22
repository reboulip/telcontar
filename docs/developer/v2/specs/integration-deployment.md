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

*Implemented in Phase 32 (AG6, `telcontar/install/`: `runtimes.py`, `manage.py`, `uninstall.py`;
the CLI is `telcontar/cli/commands/install.py`).*

- **Commands.** `tct install <runtime>... [--dry-run] [--json]`, `tct install --list [--json]` and
  `tct uninstall <runtime>... [--json]`. The runtime ids are `claude-code`, `claude-desktop`,
  `opencode`, `vscode`, `hermes` and `vibe`. User scope only, no project scope. They do not use the
  daemon. `--list` gives `{runtime, label, found, installed}` for each runtime (`found`: a known
  folder exists, or the program is on `PATH`; `installed`: the manifest has an entry). `--dry-run`
  lists the changes ("would ...") and writes nothing. Every change is listed.
- **What it writes.** Only the `telcontar` entry (`command` `tct`, `args` `["mcp"]`), and skills.
  Before it changes an existing config file, it copies it to
  `TCT_HOME/install/backups/<runtime>-<UTC stamp>.bak`.

  | Runtime | Config file | Entry |
  |---|---|---|
  | Claude Code | `~/.claude.json` | `mcpServers.telcontar` = `{type: stdio, command, args}` |
  | Claude Desktop | `claude_desktop_config.json` in `Claude` under the app-data folder (macOS `~/Library/Application Support`, Windows `%APPDATA%`, Linux `~/.config`); the Windows Store build reads `%LOCALAPPDATA%\Claude-Data\claude_*` (or `Packages\Claude_*\LocalCache\Roaming\Claude`), and install writes there when it exists | `mcpServers.telcontar` = `{command, args}` |
  | opencode | `~/.config/opencode/opencode.json` (`$XDG_CONFIG_HOME` honoured) | v2: `mcp.servers.telcontar` = `{type: local, command: [tct, mcp], enabled: true, protocol: "2026-07-28"}`; a file whose `mcp` holds v1 entries and no `servers` key keeps `mcp.telcontar` without `protocol` |
  | VS Code | `Code/User/mcp.json` under the app-data folder | `servers.telcontar` = `{type: stdio, command, args}` |
  | Hermes Agent | `~/.hermes/config.yaml` | a marked text block with a `mcp_servers:` mapping |
  | Mistral Vibe | `~/.vibe/config.toml` | a marked text block with `[[mcp_servers]]` (`name`, `transport = "stdio"`, `command`, `args`) |

- **JSON files.** A JSON config is parsed again and written with a 2-space indent; the other keys
  are kept. It is **not comment-preserving**: a file with comments, or that is not plain JSON, is
  left alone and the entry is printed to paste. (This is narrower than the bullet above, which
  hoped to preserve comments.)
- **Text files** (Hermes, Vibe). The block is bracketed by `# >>> telcontar (tct install) >>>` and
  `# <<< telcontar <<<`. A Hermes file that already has a `mcp_servers:` key is not edited: the
  entry is printed.
- **Skills.** The skills of the package (`telcontar/plugin/skills/*/SKILL.md`, today `tct-check`, `tct-analyse-document`, `tct-discover`, `tct-dialogue`, `tct-taxonomy` and `tct-ventilate`)
  are copied to `~/.claude/skills`, `~/.config/opencode/skills` and `~/.hermes/skills`. Claude
  Desktop and VS Code get none, and Vibe none either (its skills folder is not documented). A
  skill file that exists and differs is never overwritten; it is reported. One that is identical
  is recorded in the manifest as ours, so that uninstall removes it (Gate G5 first run).
- **Manifest.** `TCT_HOME/install/manifest.json` keeps, for each runtime, the config path, the
  backup path, whether `tct` created the file, the SHA-256 of the file after the install, the
  format, and the skill files with their hashes. A second `tct install` changes nothing: no new
  backup, and the manifest bytes stay the same.
- **Uninstall** (`telcontar/install/uninstall.py`, the second module allowed to delete, after
  `core/repository/purge.py`). If the config file is unchanged since the install (same hash), the
  backup is restored byte for byte, or the file is removed when `tct` created it. If it was edited
  since, only the `telcontar` entry (JSON) or the marked block (text) is removed. A skill file is
  removed only when its hash still matches (an empty skill folder goes with it). Then the manifest
  entry is dropped. A runtime that is not in the manifest answers "nothing recorded".
- **Deny rules** are **printed, not written**, with where to put them: for Claude Code,
  `Bash(rm:*)` and the same for `rmdir`, `del`, `erase`, `Remove-Item` and `shred`, under
  `permissions.deny` in `~/.claude/settings.json`; for opencode, `bash` permission patterns
  (`rm *` and so on) in `opencode.json`. The spec word is "proposes", and that is what is built.
  The other runtimes have none.
- **Home.** The install environment takes the user's home from `core.home.user_home()`, the one
  caller of `Path.home()` that is allowed.
- **Command.** The entry holds the full path of the `tct` that runs the install (`shutil.which`), or
  the value of `--command`, or `tct` when none is found. A runtime started outside a terminal (opencode
  on a managed Windows PC, Claude Desktop) does not always find `tct` on its PATH (Gate G2).
- **Confirmed in the field (Gate G2, 2026-12-08).** opencode 2.4.3 on Windows reads `mcp.servers` and
  needs `protocol`. The other formats below are still the vendors' documentation.
- **Not verified.** The formats come from the vendors' documentation read on 2026-12-07; no runtime
  was run. The first real install on each runtime has to confirm them (gate G2 checklist). Known
  doubts: VS Code's newer docs
  prefer `mcpServers` in a portable file; the Linux path of Claude Desktop is undocumented; a
  running Claude Code rewrites `~/.claude.json`, so install while it is closed.
- `tct install explorer`, `tct uninstall --all` and the setup wizard are built (see the "as built"
  sections below).

## Claude plugin (INT-02)

A plugin folder (MCP server entry + skills + slash commands from the prompts), published in a
GitHub marketplace repository, reusable by companies in a private marketplace.

*Implemented in Phase 32 (AG6):* the plugin folder is `telcontar/plugin/`: `.claude-plugin/plugin.json`,
`.mcp.json` (the `telcontar` server, `tct mcp`) and `skills/` (`tct-check`, then `tct-analyse-document` in Phase 33, `tct-discover` and `tct-dialogue` in Phase 34, `tct-taxonomy` and `tct-ventilate` in Phase 35). The marketplace file is
`.claude-plugin/marketplace.json` at the repository root, with the plugin source `./telcontar/plugin`.
There are no slash commands yet. Not verified in a real Claude Code: the place of `.mcp.json` in the
plugin comes from convention, and the documentation search did not confirm it.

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

*Implemented in Phase 37 (AL5a; `telcontar/install/setup.py`, `telcontar/cli/commands/setup.py`).*
The CLI wizard is built, and so is the app's first screen using the same steps (AL5b, below); the
managed configuration is not. Registry verbs and scheduled tasks are not part of it.

`tct setup [--answers FILE.toml] [--dry-run] [--command PROG] [--json]`. The steps run in order:

1. **Language.** `language` of `config.toml` (`en`, `fr`, `de`).
2. **Runtimes.** Calls `tct install` (`manage.install`) on each chosen runtime id, and notes the
   detected runtimes it did not connect. It prints the runtime's deny rules and where they go; it
   never writes them into the runtime's own settings.
3. **Provider** (model access for the embedded runtime). Writes `[providers.<id>]` and
   `[runtime] provider` (an unset field is removed, as `runtime.provider_set` does) and stores the
   key in the OS keyring. The `base_url` follows the rules of the provider (https, or http to this
   machine).
4. **Models** (tier 0, optional). Shows "this machine: <architecture>, RAM, AVX2, free disk", then
   for each model its tasks, size, documents per second at 1,000 tokens on a 2 vCPU host, quality
   (`quality` of `models.toml`), licence, publisher, base model and origin (a Chinese-origin flag).
   A model is marked short when the RAM is under twice its `ram_mb` or AVX2 is missing. It notes a
   missing `[local]` extra with the command `uv tool install 'telcontar[local]'`, lists each
   download ("download N MB of <key> from <mirror or Hugging Face> to <models dir>"), then pulls.
5. **Base.** An existing folder (`~` is expanded). It creates the base with `kb.init` and the chosen
   profile, scans it, and prints "a first discovery reads about R of its N documents: about T
   tokens[, about P USD at your price]". R is three rounds of the default discovery sample (ratio
   0.10, cap 30), and T is `budget.runtime_tokens` of R whole excerpts at depth `L2`: a fixed
   estimate, not a measure.
6. **Check.** Each installed runtime's entry is in place, each chosen model's files verify, the
   egress mode, and one short request to the provider unless the answer `check` is false. A
   provider problem is reported as a note with its reason, not as an error.

- **Plan first.** Every change of every step is printed before any is made ("<step>: would
  <change>", or "nothing to change"). `--dry-run` stops there. At a terminal the wizard asks its
  questions, then "Make these changes?" (default no): declining exits 3 (`approval_required`,
  `data.reason` `declined`) and changes nothing. Without a terminal and without `--answers` it exits
  2 (`invalid_argument`), with the hint to pass `--answers`. With `--answers` the file is the
  agreement and the listed changes are applied without a question (a silent install).
- **Answer file** (TOML; unknown fields are refused): `language`; `runtimes` (a list of runtime
  ids); a `[provider]` table with `id` (default `default`), `base_url`, `model`, `api`
  (`chat_completions` or `responses`), `api_version`, `price_input_per_m`, `price_output_per_m` and
  `key_env` (the name of the environment variable that holds the key); `models` (a list of tier-0
  keys); `base` (a folder); `profile`; `check` (default true). The file never holds a key: a `key`
  field is `invalid_argument`, and a `key_env` variable that is not set is refused. At a terminal the
  key is asked hidden, and empty keeps the one stored.
- **Replayable.** The same answers twice give an empty plan the second time.
- **Record.** What it changes is recorded in the install manifest, `manifest.json["setup"] =
  {config, keyring, models, bases}`: the config keys written (for example `language`,
  `providers.<id>`, `runtime.provider`), the provider ids whose key it stored, the tier-0 keys it
  downloaded (only what this run made: a provider entry or a key that was there before is not
  recorded, and `runtime.provider` goes only when it is still a provider setup made), the folders where it created a base. The record merges across runs, and the manifest
  is written only when it changes, so the same answers leave the same bytes.
  `manage.installed()` lists runtime ids only, since the manifest also holds this record.
- **Uninstall.** `tct uninstall setup` (alone or beside runtime names) removes the recorded config
  keys, the recorded keyring entries and the pinned files of the recorded models, then drops the
  record ("nothing recorded" when there is none). A base it created stays, with the user's
  documents and its `.tct` folder. It does not remove the MCP runtime entries: those stay with
  `tct uninstall <runtime>`.

*The app's wizard (Phase 37, AL5b; `telcontar/core/commands/setup.py`, `views/app/Setup.jsx`; design
in [App & runtime](app-runtime.md#the-setup-wizard-al5b)).* It runs the same `Setup` steps of
`telcontar/install/setup.py` through three daemon commands, so the plan, the record in
`manifest.json["setup"]` and `tct uninstall setup` are the same as for `tct setup`. The wizard never
writes `~/.claude/settings.json`.

- **`setup.facts {}`** (read-only, no base) returns `{language, runtimes, provider, model_lines, fits,
  profiles, default_profile}`: `runtimes` is each known runtime as `{id, label, detected,
  connected}`; `provider` is the embedded runtime's provider id or `null`; `model_lines` is the
  machine line then one line per local model (size, speed, quality, licence, origin); `fits` says per
  model whether the machine runs it well; `profiles` are the built-in ids.
- **`setup.plan {answers, key?}`** (read-only, no base) returns `{steps: [{name, changes, notes}],
  digest}`: every change the answers would make, and nothing changes. `answers` is the model of the
  `--answers` file; `key` is a separate secret field and is never part of `answers`. The digest covers
  the step names and their changes only, since the notes hold facts that drift (such as the free disk
  space).
- **`setup.apply {answers, key?, digest}`** (user only: `approval_required` for any `mcp:*` actor)
  returns `{job_id}`. It computes the plan again and refuses a different digest with
  `invalid_argument` and `data.reason` `stale_digest`. The changes run as a job of kind `setup`
  (exclusive), whose result is `{steps}`: the changes made, the base's discovery estimate and the
  final check. The key reaches the job only through the daemon's memory (a one-shot reference in the
  job's parameters), never in its stored parameters. The nested `kb.init`, `kb.open`, `kb.scan` and
  `kb.status` calls run as the actor that started the job (the app). The user config is reloaded
  afterwards.

## Delivering the engine (9.1, Q-17)

| Channel | For | Phase |
|---|---|---|
| PyPI via `uv tool install telcontar` (+ `[local]`) | technical users | unchanged, every release |
| PyInstaller build, unsigned (existing Windows workflow) | base of the packages below | 38 |
| MSI per user (WiX), unsigned, no admin — **first**; zip kept beside it | enterprise and desktop | 38 |
| MSIX (App Installer / Intune) | enterprise | backlog, with code signing |
| MSI per machine (WiX) — if IT requires it | enterprise | after 2.0 unless a gate asks for it |
| winget manifest (if winget accepts the unsigned package) | both | after 2.0 (backlog) |
| Internal mirror (Artifactory, Nexus) | enterprise | documentation only |
| MCPB extension for Claude Desktop (`server.type = binary`) | Desktop users | 38 |

**Signing (ADR-20, amended 2026-11-29).** Windows builds ship **unsigned**. SignPath Foundation
refused the application for now (the project is not yet adopted widely enough); signing is in
the roadmap backlog. Until then, a download is verified with its `.sha256` file and its build
provenance attestation, and SmartScreen can warn at first launch.

### Windows packages as built (AM3)

- **Workflow.** `.github/workflows/windows-build.yml`, called by `release.yml` (on every `v*` tag
  and by its dry run), or run by hand. Job `build` is a matrix, `fail-fast: false`:
  `windows-latest` (x64) and `windows-11-arm` (arm64). On ARM64 it uses a uv-managed Python 3.12
  and fails unless `platform.machine()` is `ARM64` (no x64 Python under emulation); uv builds
  `relate-db` there from the sdist whose hash `uv.lock` pins (Rust and LLVM on the runner).
- **Bundle.** PyInstaller one-dir (`packaging/windows/telcontar.spec`), one console program
  `tct.exe`, built with `uv sync --no-default-groups --group build --extra local`: the `[local]`
  extra (tier 0) ships; the dev group does not, and LadybugDB is excluded (Relate only). It
  carries the skills (`telcontar/plugin/skills/`) and the web views (`telcontar/web/views/*.html`,
  the MCP Apps resources).
- **Files.** `telcontar-<pep440>-windows-<x64|arm64>.zip`, `.msi` and `.mcpb`, each with
  `<file>.sha256` (`<hash>  <file>`) and a build provenance attestation
  (`gh attestation verify <file> --repo reboulip/telcontar`). Artifacts: `windows-x64`,
  `windows-arm64`, `windows-mcpb`; the MSI check evidence is `msi-check-<arch>` (not released).
- **MSI.** `packaging/windows/telcontar.wxs`, WiX 7.0.1 (`dotnet tool`, `-acceptEula wix7`,
  `-arch x64|arm64`), no WiX extension. Per user: `%LOCALAPPDATA%\Programs\Telcontar`, the folder
  added to the user `PATH`, a Start menu shortcut that runs `tct.exe app` minimized. One
  UpgradeCode for both architectures, same-version upgrades allowed. Version from
  `packaging/windows/version.py`: `major.minor.(patch*1000 + stage*100 + n)`, stage dev 0, a 1,
  b 2, rc 3, final 9 (`2.0.0rc1` → `2.0.301`, `2.0.0` → `2.0.900`). The MSI and zip sizes are
  recorded in the build job's summary.
- **MCPB.** `packaging/windows/mcpb/manifest.json` (manifest 0.3, `server.type = binary`,
  `server/tct.exe mcp`, `win32`), version in semver (`2.0.0rc1` → `2.0.0-rc.1`). Job `mcpb`
  (after both builds) lays out each zip as `server/`, then `@anthropic-ai/mcpb@2.1.2` `validate`
  and `pack`; it lists in the summary the files `pack` leaves out by name and fails if
  `tct.exe` or a web view is among them.
- **Release.** `release.yml` downloads `windows-*`: the Windows files are attached only when the
  whole Windows workflow passed (both architectures and the extension); wheel and sdist always.
  `packaging/release-notes.md` (SmartScreen, which file, the 1625 refusal and the zip, Defender's
  first-run scan, how to check a download) comes before the generated notes.
- **Dry run.** Run `release.yml` by hand: input `dry_run` (default true) builds, checks and
  attests everything, and skips the GitHub Release and the PyPI upload. Unticked on a `v*` tag, it
  publishes that tag as a tag push does.

| Verified | Where |
|---|---|
| `version.py` (formula, order, refusals) | `tests/packaging/test_version.py` (Linux CI) |
| The bundle starts, `init`, `scan`, `status`, `rebuild --graph`, MCP handshake (tools and `ui://tct/dashboard`), `tct setup` against a fake model (Pydantic AI and the OS keyring), `tct install claude-code --dry-run` lists the skills | `smoke_test.py`, both architectures, before packaging |
| The MSI declares no elevation; installs under the user profile; `tct` on a new `PATH`; the shortcut; one per-user Apps entry; the smoke test of the installed program; upgrade to a higher version; uninstall leaves no file, `PATH` entry, shortcut, Apps entry or setup key | `msi_check.ps1`, both architectures |
| A standard (non-admin) user installs the MSI; another architecture replaces an install of the same version; Claude Desktop installs the `.mcpb` | not in CI (runners are admin; manual, gate G5) |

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
- **Uninstall per target.** `tct uninstall <runtime|explorer>` (and, since Phase 37, `setup`, for what `tct setup` recorded) removes exactly what the manifest says
  that target added (Phase 32 for runtimes, Phase 38 for Explorer).
- **Uninstall everything (Phase 38, AM7).** `tct uninstall --all`: stops the daemon; removes every
  manifest entry (runtime MCP entries and skills, Explorer verbs; telcontar creates no scheduled
  task); deletes the keyring entries; then asks whether to remove the local data dir (indexes,
  caches, models) and the user config — default keep. These are telcontar's own files, so removing
  them is not a breach of "never delete", which protects the user's documents. As built: see below.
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

### `tct uninstall --all` as built (AM7)

`tct uninstall --all [--keep-data | --remove-data] [--json]` (`uninstall_all` in
`telcontar/install/uninstall.py`). `--all` takes no runtime name; `--keep-data` and
`--remove-data` need `--all` and exclude each other. The result is one `Result` per target, in
this order (`--json`: `{"results": [...]}`, the target in `runtime`). Exit code 0; a step that
raises gives a `failed: …` note and the next step runs.

1. `daemon`: `daemon.stop` to this home's daemon (`DaemonClient`, no autostart), then a wait of up
   to 10 s until `daemon/daemon.lock` is free and the process is gone (`daemon.stop` answers
   first). Checked again after step 5, because an AI app's `tct mcp` can start it again: stopped
   again, else a note. A daemon left running keeps the data (step 7).
2. One result per runtime of the install manifest: the same code as `tct uninstall <runtime>`.
3. `setup`: `tct uninstall setup` (config keys, keyring entries, downloaded model files). No OS
   keyring is now a note there too, not an error.
4. `explorer`: `tct uninstall explorer`.
5. `keyring`: `KeyStore.delete` for each provider of `config.toml` and of the setup record,
   through `providers.make_keystore`. No OS keyring: a note. The 1.x entry (service `telcontar`,
   user `llm_api_key`) is never named, and the key store refuses it.
6. `socket` (POSIX): this home's `/tmp/telcontar-<uid>/<digest>.sock` (used when the home's path
   is too long for `daemon/daemon.sock`), then that folder only if it is empty, because every home
   of the user shares it. Windows uses a named pipe: nothing to remove.
7. `data`: only when confirmed. `--remove-data` removes, `--keep-data` keeps; otherwise a terminal
   asks (`typer.confirm`, default no), and without a terminal or with `--json` the data stays. It
   removes the known entries (`DATA_ENTRIES`: `config.toml`, `config.toml.tmp`, `kbs`, `models`,
   `daemon`, `install`), never following a link, then the folder only if it is empty (other
   entries stay and are named). Refused, with a note and nothing removed, when the folder is the
   user's home or holds it, is or is under the 1.x `~/.telcontar`, or is or holds a `.tct` folder.
   Also kept when a step failed (a second run needs the install record) or a daemon still runs.
8. `bases`: for each root in `kbs/*/kb.json` whose `.tct` exists, the note "delete
   `<root>/.tct` by hand to remove its state". Read before step 7, works without a daemon, deletes
   nothing.

Never touched: HKLM, `%ProgramData%` and the machine policy file and key (an administrator's),
the 1.x folder and keyring entry, documents, `.tct/` folders and their trash. Empty folders that a
runtime install created (for example `~/.claude/skills/`) stay. No scheduled task is removed:
nothing in `telcontar/` creates one.

**MSI.** `packaging/windows/telcontar.wxs`, fragment "Uninstall": two immediate EXE custom actions
on `[INSTALLFOLDER]tct.exe`, scheduled before `InstallValidate`, `Return="ignore"`. `StopDaemon`
runs `tct daemon --stop` when `REMOVE="ALL" OR WIX_UPGRADE_DETECTED`. `RemoveIntegrations` runs
`tct uninstall --all --keep-data` when `REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE`, so an upgrade
keeps the integrations. The user's data folder (`%LOCALAPPDATA%\telcontar`) stays.

| Verified | Where |
|---|---|
| Order and one result per target; all six runtimes and the menu installed, then `--all`: the user's files byte-identical, the menu gone, HKLM never written, the 1.x keyring entry kept; data kept without a terminal, asked at a terminal (default keep), removed with `--remove-data`; the refusals; a user file in the data folder stays; a failed target keeps the data; the socket and its shared folder; no OS keyring; a real daemon stopped before its folder goes; the CLI refuses mixed requests | `tests/install/test_uninstall_all.py` (Linux; in-memory registry and keyring) |
| `tct install claude-code explorer` after the MSI install, the upgrade keeps both, `msiexec /x` leaves `~/.claude.json` byte-identical and no menu key | `msi_check.ps1`, both architectures, in the release dry run of 2026-12-20 (run 50664003381, administrator runners): all checks pass, the uninstall custom actions included. MSI 107.3 MB (x64) and 98.9 MB (arm64), 285 and 255 MB installed; install 14 s, upgrade 38 s, uninstall 21 s (x64). The runner registers the package under HKLM, so the per-user entry waits for gate G5 |
| The custom actions for a standard user; stopping a daemon through the named pipe; Credential Manager from a custom action | not yet: next Windows dry run, gate G5 |

## Windows right-click (9.3, Q-18)

Option A for 2.0: classic registry verbs under `HKCU\Software\Classes\Directory\shell` and
`Directory\Background\shell` (no admin; in Windows 11 under "Show more options"). Submenu
"Telcontar": Open dashboard · Discover this folder · Ventilate new files · Open in my agent.
`tct install explorer` / `tct uninstall explorer`. Option B (Windows 11 modern menu via
IExplorerCommand + package identity) after 2.0, once MSIX exists.

### Right-click as built (AM1)

- **Keys** (`telcontar/install/explorer.py`), under HKCU, two roots:
  `Software\Classes\Directory\shell\Telcontar` (on a folder) and
  `Software\Classes\Directory\Background\shell\Telcontar` (on a folder's background). Each root
  holds `MUIVerb=Telcontar`, `SubCommands=""` and `Icon="<tct>",0` (the icon of `tct.exe`), and the verbs `shell\01-open`, `02-discover`,
  `03-ventilate`, `04-agent`: each has `MUIVerb=<label>` and a `command` subkey whose default
  value is `"<tct>" explorer <action> "%V"`. Explorer starts `tct` itself, not through `cmd.exe`.
  Nine keys per root.
- **Labels** follow `language` in `config.toml` at install time (en, fr, de; another language
  gives en). A reinstall updates them.
- **`tct install explorer [--dry-run] [--command <tct>]`** lists every key, writes them and
  records `manifest["explorer"] = {"keys": {...}, "command": "<tct>"}`. A second install changes
  nothing. A root that exists and is not recorded is left alone. Off Windows: `not_supported`.
- **`tct uninstall explorer`** removes a root only when its keys equal the record; an edited root
  stays, with a note. Only the two roots are ever removed, whatever the manifest names.
- **Actions**: the hidden `tct explorer ACTION FOLDER` (`telcontar/cli/commands/explorer.py`). No
  action calls a model. `open`: the app's dashboard (outside a base: the list of bases).
  `discover`: makes the folder a base when no base holds it, scans, opens the discovery dialogue
  (the user sends). `ventilate`: scans the base that holds the folder, then runs the local
  `ventilate` stages on that folder (no base: an error with a hint; a base with no taxonomy yet:
  a message, and the app opens on the taxonomy journey). `agent`: starts, in the
  folder, the first runtime that telcontar is installed in and that is on `PATH` (Claude Code,
  opencode, VS Code with `code .`, Hermes, Vibe). At a terminal, the console waits for Enter after
  `discover`, `ventilate` and any error. `"D:\"` reaches the program as `D:"` and is repaired.
- **Registry seam**: `core/winregistry.py`, `make_registry()` (`None` off Windows; tests replace it
  with an in-memory fake). With `TCT_REGISTRY_ROOT` set, every key goes under that HKCU key.

| Verified | Where |
|---|---|
| Keys and values, labels and their update, idempotence, dry run, a foreign root left alone, an edited root kept, a tampered manifest, off Windows, the `%V` repair, the CLI, the four actions | `tests/install/test_explorer.py` (Linux; in-memory registry) |
| Install and uninstall in the real registry, under a disposable test key | `tests/install/test_explorer_windows.py` (`ci-windows.yml`) |
| The submenu in a classic Explorer menu, four actions, on the x86 work PC | gate G5 first run, 2026-12-21: ok |
| The submenu in Windows 11 Explorer ("Show more options") | not yet: gate G5 (ARM64 laptop) |

## Cyber validation (9.4)

- **DEP-01 supply chain**: signed binaries; CycloneDX SBOM attached to each release; build
  provenance attestations (already produced for the 1.x zip); dependencies locked by `uv.lock`;
  `pip-audit` in CI (fails on a known vulnerability without an accepted exception).
  *As built (AM4).* The `audit` job of `ci.yml` exports the locked runtime closure (every extra, no
  dev group) and runs a pinned `pip-audit` on it; `.github/pip-audit-exceptions.txt` names each
  accepted advisory with a reason and a review date (one line each; at the first run, 40
  `filelock` advisories fixed only in 4.x, held back by `huggingface-hub`). `release.yml` writes a
  source SBOM (CycloneDX 1.5, from `uv export`, both graph engines through `--all-extras`) beside
  the wheel and sdist; `windows-build.yml` writes one per architecture from the build environment
  (a superset: it also lists the build tools; on ARM64 it includes `relate-db` built from its
  pinned sdist). Wheel, sdist and every SBOM have a `.sha256` and a build provenance attestation
  (`gh attestation verify <file> --repo reboulip/telcontar`).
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
