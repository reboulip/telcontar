# Spec — Runtime integration and deployment

How telcontar reaches the user's machine, connects to an AI runtime, and leaves again without a trace.

*References: INT-01 to INT-06, DEP-01, DEP-02, DEP-06, specification sections 8 and 9, Q-17, Q-18, Q-19,
ADR-20. Code: `telcontar/install/`, `packaging/windows/`.*

## Runtime support (Q-19)

| Runtime | Support | Tested by | Install target |
|---|---|---|---|
| Claude Code | official | scripted scenario, gate checklist | `tct install claude-code`, or the plugin |
| Claude Desktop, Cowork | official | gate checklist | `tct install claude-desktop`, or the `.mcpb` extension |
| VS Code with Copilot | official | gate checklist | `tct install vscode` |
| opencode | official | scripted scenario, gate checklist | `tct install opencode` |
| Hermes Agent | community | – | `tct install hermes` |
| Mistral Vibe Code | community | – | `tct install vibe` |
| Mistral Vibe Work | not reachable: remote MCP only, declared by an administrator | – | – |

The capabilities of the runtimes change fast. Check the [client
matrix](https://modelcontextprotocol.io/extensions/client-matrix) again at each gate.

## `tct install <runtime>` (INT-01, INT-04)

`tct install <runtime>... [--dry-run]` writes the MCP server entry of a runtime, and the skills. `--list`
shows the runtimes found on the machine and those connected. The scope is the user's, never one project.
The daemon is not needed.

| Runtime | Config file | Entry |
|---|---|---|
| Claude Code | `~/.claude.json` | `mcpServers.telcontar` |
| Claude Desktop | `claude_desktop_config.json` (below) | `mcpServers.telcontar` |
| opencode | `~/.config/opencode/opencode.json` (`$XDG_CONFIG_HOME` honoured) | `mcp.servers.telcontar`, with `protocol: "2026-07-28"` |
| VS Code | `Code/User/mcp.json` in the app-data folder | `servers.telcontar` |
| Hermes Agent | `~/.hermes/config.yaml` | a marked text block |
| Mistral Vibe | `~/.vibe/config.toml` | a marked text block |

- **Claude Desktop** has its file in `Claude` under the app-data folder (macOS `~/Library/Application
  Support`, Windows `%APPDATA%`, Linux `~/.config`). The Windows Store build reads
  `%LOCALAPPDATA%\Claude-Data\claude_*`, or `Packages\Claude_*\LocalCache\Roaming\Claude`; install writes
  there when it exists.
- **opencode:** a file whose `mcp` holds entries of the old format and no `servers` keeps
  `mcp.telcontar`, without `protocol`.
- **Command.** The entry holds the full path of the `tct` that runs the install, or the value of
  `--command`: a runtime started outside a terminal does not always find `tct` on its `PATH`.
- **Backup.** Before a change, the file is copied to `TCT_HOME/install/backups/<runtime>-<UTC
  stamp>.bak`.
- **JSON files** are parsed and written again with the other keys kept. A file with comments is left
  alone, and the entry is printed to paste.
- **Text files** (Hermes, Vibe): the block sits between `# >>> telcontar (tct install) >>>` and `# <<<
  telcontar <<<`. A Hermes file that already has a `mcp_servers:` key is not edited: the entry is
  printed.
- **Skills.** The skills of the package (`telcontar/plugin/skills/*/SKILL.md`, today `tct-check`, `tct-analyse-document`, `tct-discover`, `tct-dialogue`, `tct-taxonomy` and `tct-ventilate`)
  are copied to `~/.claude/skills`, `~/.config/opencode/skills` and `~/.hermes/skills`. Claude
  Desktop and VS Code get none, and Vibe none either (its skills folder is not documented). A
  skill file that exists and differs is never overwritten; it is reported. One that is identical
  is recorded in the manifest as ours, so that uninstall removes it (Gate G5 first run).
- **Manifest.** `TCT_HOME/install/manifest.json` keeps, for each runtime, the config path, the
  backup path, whether `tct` created the file, the SHA-256 of the file after the install, the
  format, and the skill files with their hashes. A second `tct install` changes nothing: no new
  backup, and the manifest bytes stay the same.
- **Uninstall** (`tct uninstall <runtime>`). If the config file did not change since the install, the
  backup is restored byte for byte (unless the backup itself holds a telcontar entry, from an earlier
  install whose record is gone: then only the entry is taken out), or the file is removed when `tct`
  created it. If it changed, only the
  entry or the block is removed. A skill file is removed only when its hash still matches. A runtime that
  is not in the manifest answers "nothing recorded".
- **Deny rules** are **printed, not written**, with where to put them: `Bash(rm:*)` and the like for
  Claude Code, `bash` permission patterns for opencode. They matter because telcontar only guarantees
  what goes through it: the shell of a runtime can still delete.

**What is verified.** Real runs confirmed opencode on Windows (gate G2) and Claude Desktop (gate G4). The
other formats come from the documentation of the vendors, read on 2026-12-07. Known doubts: the newer VS
Code docs prefer `mcpServers` in a portable file; the Linux path of Claude Desktop is undocumented; a
running Claude Code rewrites `~/.claude.json`, so install while it is closed.

## Claude plugin (INT-02)

`telcontar/plugin/` is a Claude plugin: `.claude-plugin/plugin.json`, `.mcp.json` (the server `tct mcp`)
and `skills/`. The marketplace file is `.claude-plugin/marketplace.json` at the root of the repository,
so a company can use a private marketplace. There are no slash commands. The place of `.mcp.json` follows
the convention and was not verified in a real Claude Code.

## Setup wizard (INT-06)

`tct setup` prepares a machine in seven steps, each optional. The [first screen of the
app](app-runtime.md#the-setup-wizard-al5b) runs the same steps. *Code: `telcontar/install/setup.py`.*

| Step | What it does |
|---|---|
| Language | writes `language` in `config.toml` |
| Runtimes | runs `tct install` on the chosen ones, and prints their deny rules |
| Explorer | adds the [right-click menu](#right-click-menu), in the language of the answers. Windows only: the wizard does not offer it elsewhere, and an answer file that asks for it is refused (`not_supported`) |
| Provider | writes `[providers.<id>]` and `[runtime] provider`; stores the key in the OS keyring |
| Models | shows the machine, then each local model (size, speed, quality, licence, origin), and downloads the chosen ones |
| Base | creates a base in an existing folder, scans it, and estimates the tokens of a first discovery |
| Check | the runtime entries are in place, the model files verify, the egress mode, and one short request to the provider |

- **Plan first.** Every change of every step is printed before any is made. `--dry-run` stops there.
- **At a terminal** the wizard asks its questions, then "Make these changes?" (default no). A no changes
  nothing and exits 3 (`approval_required`, `declined`). Without a terminal and without `--answers`, it
  exits 2.
- **From 1.x.** While 2.x has no provider, the wizard starts from the endpoint and the model of
  `~/.telcontar/config.env`, and copies the 1.x key when none is given (`telcontar/agent/legacy_1x.py`); an
  answer file with no `[provider]` does the same. The 1.x files and key are never changed.
- **With `--answers FILE.toml`** the file is the agreement: the changes are applied without a question (a
  silent install).
- **The same answers twice** give an empty plan the second time.
- A model is marked short when the RAM is under twice its need, or when AVX2 is missing. Without the
  `[local]` extra, the wizard gives the command that adds it.
- The estimate of the discovery is a fixed one, for three rounds of the default sample. It is not a
  measure.
- A problem with the provider is a note, not an error.

**Answer file** (unknown fields are refused):

| Key | Value |
|---|---|
| `language` | `en`, `fr` or `de` |
| `runtimes` | a list of runtime ids |
| `explorer` | `true` adds the right-click menu; default false |
| `[provider]` | `id` (default `default`), `base_url`, `model`, `api`, `api_version`, `price_input_per_m`, `price_output_per_m`, `key_env` |
| `models` | a list of local model keys |
| `base`, `profile` | a folder; a profile |
| `check` | default true |

The file never holds a key: a `key` field is refused. `key_env` names the environment variable that holds
it. At a terminal the key is asked hidden, and an empty answer keeps the stored one.

**Record and uninstall.** The install manifest records under `setup` only what the wizard itself changed:
`config` keys, `keyring` entries, `models`, `bases`. `tct uninstall setup` removes the recorded keys,
keyring entries and model files. A base that it created stays, with the documents and `.tct/`. The
right-click menu has its own record: `tct uninstall explorer` removes it.

**For the app,** three daemon commands run the same steps: `setup.facts`, `setup.plan` and `setup.apply`
([Daemon & CLI](daemon-cli.md#setup)). The key reaches the job through the daemon's memory only, never
its stored parameters.

## Delivering the engine (Q-17)

| Channel | For | Status |
|---|---|---|
| PyPI: `uv tool install telcontar` (and `[local]`) | technical users | every release |
| MSI per user, unsigned, no administrator; a zip beside it | desktop and enterprise | every release |
| MCPB extension for Claude Desktop | Desktop users | every release |
| Internal mirror (Artifactory, Nexus) | enterprise | documentation only |
| MSIX (App Installer, Intune) | enterprise | backlog, with code signing |
| winget; MSI per machine | both; enterprise | after 2.0 |

**Signing (ADR-20).** The Windows builds are **unsigned**: SignPath Foundation refused the application
for now, because the project is not yet adopted widely enough. A download is verified with its `.sha256`
file and its build provenance attestation. SmartScreen can warn at the first launch.

### Windows packages

`.github/workflows/windows-build.yml` builds for x64 (`windows-latest`) and arm64 (`windows-11-arm`).
`release.yml` calls it on every `v*` tag.

- **Bundle.** PyInstaller one-dir (`packaging/windows/telcontar.spec`), one console program `tct.exe`. It
  holds the `[local]` extra, the skills and the web views. LadybugDB is left out.
- **Python 3.14** in both, the newest version with ONNX Runtime wheels. The icon is
  `packaging/windows/telcontar.ico`, drawn from `docs/assets/favicon.svg` up to 48 px
  and from `docs/assets/logo.svg` above.
- **ARM64** uses a uv-managed Python, and fails unless Python itself is ARM64. uv builds `relate-db`
  there from the sdist whose hash `uv.lock` pins.
- **Files:** `telcontar-<pep440>-windows-<x64|arm64>.zip`, `.msi` and `.mcpb`, each with a `.sha256` and
  an attestation
  (`gh attestation verify <file> --repo reboulip/telcontar`).
- **MSI** (`packaging/windows/telcontar.wxs`, WiX 7.0.1). Per user, in
  `%LOCALAPPDATA%\Programs\Telcontar`. It adds that folder to the user `PATH`, and a Start menu shortcut
  that runs `tct.exe app`. Both architectures share one UpgradeCode, and an upgrade to the same version
  is allowed.
- **MSI version:** `major.minor.(patch*1000 + stage*100 + n)`, with the stage dev 0, a 1, b 2, rc 3,
  final 9. So `2.0.0rc1` is `2.0.301` and `2.0.0` is `2.0.900` (`packaging/windows/version.py`).
- **MCPB** (`packaging/windows/mcpb/manifest.json`, `server.type = binary`). The job lays out each zip as
  `server/`, validates and packs. It fails if `pack` leaves out `tct.exe` or a web view.
- **Release.** The Windows files are attached only when the whole Windows workflow passed; the wheel and
  the sdist always. `packaging/release-notes.md` comes before the generated notes.
- **Dry run.** Run `release.yml` by hand: `dry_run` (default true) builds, checks and attests everything,
  and publishes nothing. Unticked on a `v*` tag, it publishes that tag.

| Verified | Where |
|---|---|
| the version formula | `tests/packaging/test_version.py` (Linux) |
| the bundle: start, `init`, `scan`, `status`, graph rebuild, MCP handshake, `tct setup` against a fake model, `tct analyze --run` where that model calls a tool, the skills | `smoke_test.py`, both architectures |
| the MSI: no elevation, install, `PATH`, shortcut, Apps entry, upgrade, uninstall without a rest | `msi_check.ps1`, both architectures |
| a standard user installs the MSI; another architecture replaces the same version; Claude Desktop installs the `.mcpb` | by hand, gate G5 (the CI runners are administrators) |

### SignPath checklist (backlog)

Kept for a later application, when the adoption has grown. The first one was filed on 2026-11-28 and
refused on 2026-11-29 ([record](../poc/windows-packaging.md)). The maintainer files the form at
<https://signpath.org/apply>. The [conditions](https://signpath.org/terms) were checked: OSI licence, no
proprietary component, GitHub-hosted runners, MFA, announced system changes, and an uninstall.

If it is accepted:

1. **Secrets.** SignPath gives an organization id, a project slug and a signing policy. Store an API
   token as `SIGNPATH_API_TOKEN`, and
   `SIGNPATH_ORGANIZATION_ID` as a variable. Keep MFA on for GitHub and SignPath.
2. **Workflow.** In `windows-build.yml`, upload the unsigned build with `actions/upload-artifact`. Its
   output is a ZIP, so the root of the artifact configuration is `<zip-file>` (or use `archive: false`
   with `skip-decompress: true`). Then call `signpath/github-action-submit-signing-request@v3` with
   `api-token`, `organization-id`, `project-slug`, `signing-policy-slug`, `github-artifact-id`,
   `wait-for-completion: true` and `output-artifact-directory`. Attach the signed output. SignPath
   verifies the origin itself; its policies can forbid reruns and self-hosted runners.
3. **Artifact configuration.** Authenticode for our `.exe` files, and `.dll` if any; `.msix` when it
   exists. Enforce the metadata (product name = project name). Bundled upstream DLLs stay as they are.
4. **Approval.** The maintainer approves each signing request by hand, so a release waits for that.
5. **MSIX.** The `Publisher` of `AppxManifest.xml` must equal the subject of the SignPath certificate:
   take the exact string from the first signed artifact. The hash algorithm of the block map must be
   SHA-256.
6. **Docs.** Restore the "Code signing policy" section of the README (mandatory sentence, roles, privacy
   statement), remove the "not code-signed" warning of the installation page, and add the pointer to the
   release notes: the conditions ask for it on the download pages.

## Uninstall and system changes

- **Announce.** `tct setup`, `tct install` and `tct models pull` list every change before they make it,
  and record it in the install manifest.
- **Take back.** `tct uninstall <target>` removes exactly what the manifest says that this target added.
- **Never touched:** the user's documents, the `.tct/` folder of every base with its trash, and the root
  `README.md` sheets. The output says how to remove the memory of a base by hand.
- **Packages.** The MSI has an entry in the Windows "Apps", and its uninstall runs `tct uninstall --all
  --keep-data`. An MSIX could not run code at uninstall, so the user would have to remove the
  integrations first.
- **PyPI installs:** `tct uninstall --all`, then `uv tool uninstall telcontar`.

### `tct uninstall --all`

`tct uninstall --all [--keep-data | --remove-data]` takes back everything, step by step. Each step gives
one result. A step that fails is reported, and the next one runs. The exit code is 0.

| Step | What it does |
|---|---|
| `daemon` | stops it, and waits up to 10 s for its lock. Checked again after `keyring`, because the `tct mcp` of an AI app can start it again |
| each runtime | as `tct uninstall <runtime>` |
| `setup` | as `tct uninstall setup` |
| `explorer` | as `tct uninstall explorer` |
| `keyring` | deletes the key of each provider of `config.toml` and of the setup record. The 1.x entry is never named |
| `socket` (POSIX) | removes this home's socket in `/tmp/telcontar-<uid>/`, and that folder only if it is empty: the user's homes share it |
| `data` | removes the local data folder, only when confirmed |
| `bases` | names the `.tct` folder of each base, to delete by hand. It deletes nothing |

**The data folder.** `--remove-data` removes it, `--keep-data` keeps it. Otherwise a terminal asks
(default no); without a terminal, or with `--json`, it stays.

- It removes the known entries (`config.toml`, `kbs`, `models`, `daemon`, `install`), never follows a
  link, and removes the folder only if it is then empty. Other files stay and are named.
- It refuses when the folder is the user's home or holds it, is or is under the 1.x `~/.telcontar`, or is
  or holds a `.tct` folder.
- It is kept when a step failed, because a second run needs the install record, and when a daemon still
  runs.
- These are telcontar's own files. "Never delete" protects the user's documents.

Also never touched: HKLM, `%ProgramData%`, the machine policy, the 1.x folder and keyring entry. Empty
folders that an install created (for example `~/.claude/skills/`) stay. telcontar creates no scheduled
task.

**MSI.** Two custom actions run `tct.exe` before `InstallValidate`, and their failure is ignored:

| Action | Runs | When |
|---|---|---|
| `StopDaemon` | `tct daemon --stop` | uninstall and upgrade |
| `RemoveIntegrations` | `tct uninstall --all --keep-data` | uninstall only, so an upgrade keeps the integrations |

| Verified | Where |
|---|---|
| the order, one result per target, the six runtimes and the menu, the data folder and its refusals, a real daemon stopped first | `tests/install/test_uninstall_all.py` (Linux; in-memory registry and keyring) |
| after an MSI install: the upgrade keeps the integrations; `msiexec /x` leaves `~/.claude.json` byte-identical and no menu key | `msi_check.ps1`, both architectures |
| the custom actions for a standard user; the named pipe; Credential Manager from a custom action | not yet: gate G5 |

Measured in the release dry run of 2026-12-20 (run 50664003381, administrator runners): MSI 107.3 MB
(x64) and 98.9 MB (arm64), 285 and 255 MB installed; on x64, install 14 s, upgrade 38 s, uninstall 21 s.
That runner registers the package under HKLM, so the per-user entry waits for gate G5.

## Right-click menu

Classic registry verbs under HKCU, so no administrator is needed (Q-18). In Windows 11 they are under
"Show more options". The submenu "Telcontar" has four actions: Open dashboard, Discover this folder,
Ventilate new files, Open in my agent. The modern Windows 11 menu needs a package identity, so it comes
after 2.0, with MSIX.

- **Keys** (`telcontar/install/explorer.py`), under HKCU, two roots:
  `Software\Classes\Directory\shell\Telcontar` (on a folder) and
  `Software\Classes\Directory\Background\shell\Telcontar` (on a folder's background). Each root
  holds `MUIVerb=Telcontar`, `SubCommands=""` and `Icon="<tct>",0` (the icon of `tct.exe`), and the verbs `shell\01-open`, `02-discover`,
  `03-ventilate`, `04-agent`: each has `MUIVerb=<label>` and a `command` subkey whose default
  value is `"<tct>" explorer <action> "%V"`. Explorer starts `tct` itself, not through `cmd.exe`.
  Nine keys per root.
- **Labels** follow `language` in `config.toml` at install time, or the language of the setup answers,
  else the one of the system (en, fr, de; another language gives en). A reinstall updates them.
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

## Updates

*Code: `telcontar/install/update.py`, `core/commands/update.py`, `cli/commands/update.py`,
`packaging/windows/telcontar.wxs`.*

- **Newer release.** The highest version among the published GitHub releases. A pre-release counts only
  for a user who runs one. It is asked for on a click, by `tct update`, and when the app opens unless
  `[updates] check = false` (default true). Nothing is installed without a click.
- **MSI install.** The job `update` downloads the MSI of the program's architecture to
  `TCT_HOME/updates/telcontar.msi` (one file, that the next update replaces), checks its SHA-256, and runs
  `msiexec /i … /passive /norestart RELAUNCH=1`, with a log beside it. It is refused while another job
  runs. A refusal of the installer (1625, 1602) is the job's error `update_failed`.
- **What the MSI does,** by hand or not. The installed version runs `tct daemon --stop-all`: it stops the
  daemon, waits for its end, then ends every other `tct.exe` of that install. A `tct mcp` that an AI app
  keeps open would hold the files, and Windows would ask for a restart. Then the program is replaced; the
  data folder, `PATH` and integrations stay. `RELAUNCH=1` runs `tct app` at the end.
- **uv, zip, MCPB.** The app and `tct update` say what to run, or give the release page.
- **Skills.** At each start the daemon brings the recorded skills to its own version
  (`refresh_skills`): one that the user edited or removed is left alone, a new one is added. The config
  entries of the runtimes do not change: the path of the program is the same.
- *Known limits.* An AI app must be closed and opened again to get its server back. A skill that a new
  version drops stays in place. A version older than 2.0.0 does not know `--stop-all`.

## Cyber validation (9.4)

**Supply chain (DEP-01)**

- `uv.lock` locks the dependencies. The `audit` job of `ci.yml` runs a pinned `pip-audit` on the locked
  runtime closure, every extra included. `.github/pip-audit-exceptions.txt` names each accepted advisory,
  with a reason and a review date. The same job runs `npm audit` on the lockfiles of `views/` and
  `packaging/windows/mcpb-tools/`, with no exceptions.
- Each release has CycloneDX SBOMs: one for the source, and one per Windows architecture (it also lists
  the build tools).
- The wheel, the sdist, the Windows files and the SBOMs have a `.sha256` and a build provenance
  attestation.
- The binaries are not signed (see above).

**Minimal surface (DEP-02):** no elevation, no system service, no network port beyond loopback ([Daemon &
CLI](daemon-cli.md)).

**Egress, enterprise policy, secrets (DEP-03 to DEP-05):** [Safety & policy](safety-policy.md).

**Validation dossier (DEP-06):** the [Security model](../../security-model.md) holds the architecture,
the flows, the data processed and the threat model, ready for an impact assessment.

## Acceptance criteria

1. `tct install` then `tct uninstall` for each supported runtime leaves config files byte-identical to
   the original (golden files in tests).
2. A clean Windows 11 VM (manual, gate G5): the unsigned package installs without admin, the right-click
   submenu appears, `tct setup` completes, Claude Code sees the server.
3. Release CI publishes wheel, sdist, Windows build, SBOM and attestations; `pip-audit` is green.
