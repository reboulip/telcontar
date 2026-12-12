# Installation

!!! warning "Telcontar 1.x"
    This page describes telcontar 1.x. Its code was removed from `develop` in Phase 31 and lives on the [maint/1.x](https://github.com/reboulip/telcontar/tree/maint/1.x) branch. The 2.x documentation comes with 2.0 (Phase 38).

## Windows: standalone download

On Windows you can skip Python and uv. Each [GitHub release](https://github.com/reboulip/telcontar/releases) carries `telcontar-<version>-windows-x64.zip`.

1. Download the zip and its `.sha256` file.
2. Unzip the whole folder. Do not run `telcontar.exe` from inside the zip.
3. Double-click `telcontar.exe`. The setup wizard opens.

`telcontar-cli.exe`, in the same folder, is the console build. Use it from a terminal (`telcontar-cli.exe --version`, `--auto-class`). Keep both files together.

If the app does not start, read `%USERPROFILE%\.telcontar\telcontar.log`.

!!! warning "The build is not code-signed"
    Windows SmartScreen can show "Windows protected your PC" on first launch. Choose **More info**, then **Run anyway**. On a managed PC, application-control policy can block unsigned programs. In that case, use `uv tool install telcontar` below — it needs no `.exe` download.

    Code signing is planned for later. Until then, check the download as shown below.

To check the download, compare the hash and verify where the build came from:

```powershell
(Get-FileHash telcontar-<version>-windows-x64.zip -Algorithm SHA256).Hash   # must match the .sha256 file
gh attestation verify telcontar-<version>-windows-x64.zip --repo reboulip/telcontar
```

The CI workflow builds the zip from the tagged source. It runs the finished build through a start-up and MCP-server test before it attaches the zip to the release.

---

!!! warning "Windows on ARM64: 2.0 alpha"
    The 2.0 alpha depends on `relate-db`, which has no Windows ARM64 wheel on PyPI, so
    `uv tool install` of the alpha fails there. Use the x64 zip above: it runs under emulation.
    From a clone, the native install is `uv sync --no-install-package relate-db`, with
    `engine = "ladybug"` under `[graph]` in the user `config.toml`.

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.12+ | Tested on 3.12 and 3.13 |
| [uv](https://docs.astral.sh/uv/) | Package and environment manager |
| OpenAI-compatible endpoint | Azure OpenAI, Mammouth, or any other provider with an OpenAI-compatible chat-completions API |

### Install uv

=== "Windows (PowerShell)"
    ```powershell
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    ```

=== "macOS / Linux"
    ```bash
    curl -LsSf https://astral.sh/uv/install.sh | sh
    ```

---

## Install telcontar

=== "From PyPI (recommended)"
    ```bash
    uv tool install telcontar
    ```

=== "From GitHub"
    ```bash
    uv tool install git+https://github.com/reboulip/telcontar.git
    ```

=== "From a local clone"
    ```bash
    git clone https://github.com/reboulip/telcontar.git
    cd telcontar
    uv tool install .
    ```

`uv tool install` places `telcontar` in your PATH so you can run it from any directory.

---

## First run

Launch the app once to complete the setup wizard:

```bash
telcontar
```

The wizard asks for your AI service URL and API key, then saves them securely (OS credential store on Windows and macOS, or `~/.telcontar/config.env` as fallback). No manual editing of config files required.

!!! tip
    You can re-open the settings at any time from any page using the nav bar's **Settings** tab or the **⚙ Settings** entry in the sidebar.

---

## Verify the install

```bash
# Confirm the entry point resolves
telcontar --help

# Check the installed version
telcontar --version

# Run the test suite (if you cloned the repo)
uv run --group test pytest -q
```

---

## Entry points

| Command | What it does |
|---|---|
| `telcontar` | Launches the NiceGUI web UI, by default in its own native window (via `pywebview`, Windows only — falls back to a browser tab automatically if unavailable) — the normal way to use telcontar |
| `telcontar-server` | Starts the MCP server over stdio (usually invoked automatically by the host) |

Both accept `--help` and `--version`, which print and exit immediately without launching either UI or the server.

`telcontar` also accepts `--browser` (launches the web UI in the system browser instead of a native window) and `--target PATH` (skips the landing page's directory picker and jumps straight to a run for `PATH`).

`telcontar --auto-class --target PATH [--dry-run]` runs headless: it never opens the web UI. For a directory telcontar has already organized, it analyzes the **new** documents sitting directly at the root, records them in the registry, and moves each into one of the folders that already exist. Nothing else changes: no renames, no new folders, no quarantine, and no approval prompt (the flag is your consent for that run, whatever `APPROVAL_MODE` says). The directory must already contain `.organizer/`, `INDEX.md` and `.organizer/registry.json`; otherwise the command exits with code 2 and leaves the directory untouched. New documents in sub-folders are reported but not touched, duplicates stay where they are, and a document with no fitting folder (or whose move would collide with an existing name) is left in place. After moving, it refreshes `INDEX.md` and `manifest.json`, then re-composes `SUMMARY.md` with one LLM call. `--dry-run` still analyzes and places (so it calls the LLM) but records nothing, moves nothing, writes no index or summary, and prints "Would file N of M". `--dry-run` is only valid with `--auto-class`. Exit codes: `0` done (including nothing to do or documents left in place), `1` done with errors (analysis failures, failed moves, or a failed index/summary refresh), `2` precondition or configuration error.

---

## Uninstall

telcontar changes nothing in the Windows registry, adds no service, scheduled task or start-up
entry, and installs nothing outside the places below.

1. Remove the program:
    - **Windows zip:** delete the unzipped folder.
    - **uv / PyPI:** run `uv tool uninstall telcontar`.
2. Remove your settings and logs: delete the folder `%USERPROFILE%\.telcontar\` (Windows) or
   `~/.telcontar/` (macOS, Linux).
3. Remove the stored API key: in **Windows Credential Manager** (Windows Credentials), delete the
   generic credential named `telcontar` (or `llm_api_key@telcontar`); on macOS, delete the `telcontar` item in Keychain Access.

Your documents stay as they are. In each directory you organized, telcontar's memory is the
`.organizer/` folder and the quarantine folder (`_quarantine/` by default). telcontar never deletes
them for you: delete `.organizer/` if you no longer want the memory, and review `_quarantine/`
before you delete anything in it.

---

## Advanced: developer setup

If you want to contribute or run the full test suite, clone and sync the dev dependencies instead:

```bash
git clone https://github.com/reboulip/telcontar.git
cd telcontar
uv sync --all-groups
```

For dev, point `LLM_BASE_URL`/`LLM_API_KEY` at your endpoint via a `.env` file in the project root.  See [Configuration](configuration.md) for the full reference.

For the full toolchain (ruff, mypy, ty, pre-commit hooks) and contribution workflow, see [Contributing](../developer/contributing.md).
