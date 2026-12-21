# Contributing

## Development setup

```bash
git clone https://github.com/reboulip/telcontar.git
cd telcontar

# Install runtime + dev + test dependencies in one call — separate `uv sync`
# calls each resync to exactly the groups named on that call, so running
# `--group dev` then `--group test` separately uninstalls the dev-only tools.
uv sync --group dev --group test

# Activate the pre-commit hook (one-time per clone)
uv run pre-commit install
```

Run the CLI from the clone with `uv run tct ...`. The tests need no model and no key. To try the built-in runtime or a real AI runtime by hand, point `TCT_HOME` at a scratch folder first, so your real settings, bases and keyring entries stay apart, then run `uv run tct setup`. See [Configuration](../getting-started/configuration.md) for the settings.

---

## Toolchain

| Tool | Purpose | Command |
|---|---|---|
| **ruff** | Lint + format | `uv run ruff check .` / `uv run ruff format .` |
| **mypy** | Type checking (CI gate) | `uv run mypy telcontar` |
| **ty** | Type checking (fast local check) | `uv run ty check telcontar` |
| **pytest** | Tests | `uv run --group test pytest` |
| **pre-commit** | Runs the above on `git commit` | `uv run pre-commit run --all-files` |
| **mkdocs** | Docs (local preview) | `uv run --group docs mkdocs serve` |

Run all checks before opening a PR:

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy telcontar && uv run ty check telcontar && uv run --group test pytest -q
```

### Windows bundle

The release workflow builds the Windows bundle with PyInstaller (`packaging/windows/telcontar.spec`, run by `.github/workflows/windows-build.yml` on `windows-latest` for x64 and `windows-11-arm` for ARM64). The spec also builds on Linux, which is enough to check the freeze logic locally:

```bash
uv sync --no-default-groups --group build --extra local
uv run --no-sync pyinstaller --noconfirm packaging/windows/telcontar.spec
uv run --no-sync python packaging/windows/smoke_test.py dist/telcontar
```

It is a one-dir build (the folder is still named `telcontar`) with one console executable, `tct.exe` (entry `telcontar.cli.main:main`). The `[local]` extra ships in it; the dev group does not. The smoke test checks that the bundle starts and reports its version, runs `init`, `scan`, `status` and `rebuild --graph` on a small folder, answers an MCP handshake (the tools and the view resources), runs `tct setup` against a local fake model, and ships the skills (`tct install claude-code --dry-run`). If you add a package that ships data files, loads plugins by name, or is imported dynamically, add it to the `collect` list in the spec — the smoke test catches a missing import only if those commands touch it. Run **Actions → Windows build → Run workflow** to test a branch without tagging.

### Windows packages and the release dry run

`windows-build.yml` packages each bundle as a zip and a per-user MSI (`packaging/windows/telcontar.wxs`, WiX 7.0.1 as a `dotnet tool`; the MSI version comes from `packaging/windows/version.py`), writes a CycloneDX SBOM of the build environment, then runs `packaging/windows/msi_check.ps1`: install, `tct` on the new `PATH`, the Start menu shortcut, the installed program's smoke test, the integrations, an upgrade, and an uninstall that must leave nothing behind. A last job packs the Claude Desktop extension (`packaging/windows/mcpb/manifest.json`, `@anthropic-ai/mcpb`) from both zips. Every file gets a `.sha256` and a build provenance attestation.

To rehearse a release without publishing, run **Actions → Release → Run workflow** with `dry_run` ticked (the default): it builds, checks and attests everything and skips the GitHub Release and PyPI.

!!! warning "Windows-only parts: verified in CI dry runs only"
    These parts are built and tested on GitHub's Windows runners, which run as administrators. Clean-VM validation is gate G5 (a clean Windows 11 machine with a standard user), not yet run:

    - the right-click verbs (`telcontar/install/explorer.py`): unit tests on an in-memory registry, and `tests/install/test_explorer_windows.py` on the real registry under a disposable test key; their look in Windows 11 Explorer is unchecked;
    - the MSI as a standard user, and its uninstall custom actions (`StopDaemon`, `RemoveIntegrations`, which runs `tct uninstall --all --keep-data`), including the daemon stop through the named pipe and Credential Manager from a custom action; the integration checks of `msi_check.ps1` (Claude Code entry and right-click menu kept by an upgrade, gone after `msiexec /x`) pass in the release dry run, but only on an administrator runner (see the [integration spec](v2/specs/integration-deployment.md#tct-uninstall-all-as-built-am7));
    - the machine policy's registry source and owner check (`tests/core/test_machine_policy_windows.py`, with the values under a test key, never real HKLM);
    - Claude Desktop installing the `.mcpb` extension.

### Views

The view pages (MCP Apps and the local browser page) are Preact sources in `views/`. The built pages are committed in `telcontar/web/views/`, so Node is needed only to change a view (CI uses Node 22):

```bash
npm --prefix views ci
npm --prefix views test        # component tests, both transports
npm --prefix views run build   # rewrites telcontar/web/views/*.html: commit the result
```

A page is a folder of `views/` with an `index.html` (today `plan`, `taxonomy`, `review`, `bundle` and `app`): the build writes it to `telcontar/web/views/<page>.html`, and the MCP server registers each built page named by `VIEWS` as `ui://tct/<page>` with its app-only tool `view_<page>`. What a page may load and do is declared in `VIEWS` (`telcontar/core/views.py`). The `app` page (`views/app/`, the shell of `tct app`) is the exception: it is built like the others, but it is not a view, so it has no MCP resource and no tool; it uses no MCP SDK, only the `appTransport` of `views/shared/adapter.js`, and each of its screens is listed in `views/app/screens.js`. Its tests are `views/test/app.test.jsx` (component tests), `tests/web/test_app_routes.py`, `tests/daemon/test_app_link.py`, `tests/cli/test_cli_app.py` and `tests/core/test_commands_app.py`. Its strings are `views/shared/strings/app.{en,fr,de}.json`, which `tests/web/test_catalogues.py` checks, together with the three-language tables of `telcontar/mcp/strings.py`. `views/package.json` pins two libraries: `cytoscape` 3.35.1 (the `subgraph` page, Phase 37 AL4) and `d3-hierarchy` 3.1.3 (for the dashboard to come).

`.github/workflows/views.yml` runs the three steps and fails when a committed page differs from a rebuild (on pull requests to `main`, by hand, and on pushes to `develop` or `feat/**` that touch `views/`, `telcontar/web/views/` or the workflow).

`tests/journeys/test_views.py` opens the local page in a real browser through Playwright: the `chromium` on `PATH`, else an installed Chrome. It is skipped without a browser, unless `TCT_REQUIRE_BROWSER` is set (the CI job sets it).

### Pre-commit hooks

`.pre-commit-config.yaml` wires the table above (minus pytest — the full
suite is too slow for a per-commit hook) into `git commit`, plus routine
hygiene checks (trailing whitespace, end-of-file newline, merge-conflict
markers, large files, TOML/YAML syntax). `ruff format` and `ruff check --fix`
auto-fix in place; a hook that modifies files reports as failed on that run
so you can review the diff, re-stage, and commit again. mypy and ty run
project-wide (`pass_filenames: false`) rather than per-changed-file, since
type checking needs whole-project context. All local (Python) hooks run
through `uv run`, so they always use the exact tool versions pinned in
`uv.lock` — never a separately-managed version.

The full test suite is too slow for a per-commit hook, so it isn't wired
into pre-commit at all. It still gates every commit through the `/test-select`
workflow step (see Workflow automation below) and every PR through the CI
gate.

---

## Branch model

| Branch | Role | Merge strategy |
|---|---|---|
| `main` | Protected stable releases | PR only, **no squash** |
| `develop` | Integration branch | Direct push allowed |
| `feat/<name>` | One feature / one ROADMAP item | Sub-branch of `develop`; squash-merge into `develop` |
| `fix/<name>` | Bug fix on develop | Same as `feat/` |
| `hotfix/<name>` | Urgent fix on `main` | Branch from `main`; PR back; then merge `main` → `develop` |

### Merge rules

- **Feature/fix → `develop`:** local squash-merge (`git merge --squash`), one commit per feature. No PR required.
- **`develop` → `main`:** PR only, **no squash** (full `develop` history preserved on `main`).
- **Hotfix → `main`:** PR only, no squash. Immediately after: merge `main` into `develop`.
- **Never push directly to `main`.**

### Commit message convention

```
<type>: <summary in imperative mood, ≤72 chars>
```

Types: `feat`, `fix`, `chore`, `docs`, `test`, `refactor`.

Example: `feat: add find_modified_documents to registry`

---

## Workflow automation

The project ships several Claude Code skills and agents for development workflow:

| Tool | Purpose |
|---|---|
| `/dev-pipeline` | Full sprint orchestrator — reads ROADMAP.md, implements items on `feat/` branches |
| `/test-select` | Runs minimal pytest scope for the current branch's changes — call before every commit |
| `doc-keeper` agent | Updates docs at the end of each feature step — runs before the commit |
| `feature-forecast` agent | Background prefetch — pre-reads codebase for the next ROADMAP item |

---

## Writing tests

Tests live in `tests/`. The suite uses `pytest-asyncio` with `asyncio_mode = "auto"` (configured in `pyproject.toml`).

```bash
uv run --group test pytest -q                  # full suite (without `slow` tests)
uv run --group test pytest tests/core/test_scan_crash_points.py  # single module
uv run --group test pytest -m slow             # only the `slow` tests
uv run --group test pytest tests/mcp -m slow   # the MCP startup gate and the SDK 1.x client test
uv run --group test pytest --cov --cov-report= # with coverage, as CI does
uv run --group test coverage report --fail-under=85
uv run --group test coverage report --include="telcontar/core/*" --fail-under=90
```

CI gates coverage at 85 % overall and 90 % for `telcontar/core`. Coverage also counts the daemon and the MCP facade, which run in child processes (`[tool.coverage.run]`: `patch = ["subprocess"]`, `parallel`, `sigterm`); `telcontar/daemon/_win32.py` is omitted. `tests/mcp/test_sdk_v1_client.py` runs an SDK 1.28 client from its own environment (`tests/mcp/client_v1/`, with its own `pyproject.toml` and lock) through `uv run --project`, so it needs `uv` and the network. `tests/daemon/test_acceptance.py` holds the daemon acceptance scenarios (S2, S5, S6, S9, S10).

The full default suite takes about 20 minutes (2783 tests, measured 2026-12-20). The 1.x suite (about 1,230 tests) was deleted with the 1.x code in Phase 31.

`testpaths` is `tests`, so a bare `pytest` never collects code outside it. Tests marked `slow` (medium/large corpus or long scenarios) are deselected by default.

**Tests** (for the `telcontar/` package) go in `tests/core/`, `tests/cli/`, `tests/daemon/`, `tests/mcp/`, `tests/contract/`, `tests/web/`, `tests/agent/`, `tests/journeys/` and `tests/corpusgen/`, with shared helpers in `tests/support/`. An autouse fixture in `tests/conftest.py` points `TCT_HOME` at a temporary directory for every test, so 2.x code never touches real user state, and sets `TCT_IN_PROCESS=1` so that the CLI and `connect()` run the core in the test process instead of starting a daemon. `tests/daemon/` tests the daemon itself: its `daemon_home` fixture (`tests/daemon/conftest.py`) unsets `TCT_IN_PROCESS`, uses a short temporary `TCT_HOME` (a Unix socket path is limited to about 100 bytes, and `tmp_path` can be longer) and kills the daemon in its teardown, so a daemon test must stop the daemon it starts or rely on that fixture. The contract suite in `tests/contract/` runs against both `InProcessClient` and `DaemonClient`; four tests that use test-only commands skip on the daemon. A Windows job (`.github/workflows/ci-windows.yml`, a matrix of `windows-latest` and `windows-11-arm`) runs `tests/core`, `tests/daemon`, `tests/mcp`, `tests/contract`, `tests/web` and `tests/agent`, then a smoke test (`tct --version` and an import of `magika`, `onnxruntime` and `markitdown`), on pull requests to `main`, by hand, and on pushes to `develop` or to a `feat/**` branch that touch the daemon, `telcontar/mcp`, `telcontar/core`, `telcontar/web`, `telcontar/agent`, `tests/web`, `tests/agent`, `tests/daemon`, `tests/mcp`, `tests/contract`, `pyproject.toml`, `uv.lock` or the workflow itself, because the 2.x core and the daemon (named pipe, WMI launch, Job Objects) have Windows-only code paths that the Linux job cannot exercise. `tests/daemon/test_windows.py` runs only there; the managed-PC proof of the WMI launch is a manual check at Gate G2. `pywin32` is a direct dependency on Windows. The `[tool.uv] constraint-dependencies` entry `magika<0.6.3` keeps `onnxruntime` installable on Windows ARM64 (D-14), and `aiofile<3.14` keeps `caio` on its pure 0.13 wheel (caio 1.0 is a Rust build with no win_arm64 wheel; `aiofile` comes in through `fastmcp-slim[client]`, a dependency of `pydantic-ai-slim[mcp]`). The embedded runtime's packages (`pydantic-ai-slim[mcp]==2.82.0`, `openai`) are core dependencies, but not the `[openai]` extra, which pulls `tiktoken`, with no win_arm64 wheel; the Windows bundle (`packaging/windows/telcontar.spec`) copies the metadata of `pydantic-ai-slim`, `genai-prices`, `fastmcp-slim`, `mcp` and `openai`. The daemon reads three `[daemon]` keys of `config.toml` at start: `idle_timeout` (seconds, default 900), `watch` (default `true`) and `watch_debounce` (seconds, default 2.0); `tests/daemon/test_watcher.py` covers the file watcher, and a test that must not see the watcher can set `watch = false`. `uv.lock` is also locked for Windows ARM64 (`[tool.uv] required-environments`), so run `uv lock` after a dependency change and commit the result. `tests/mcp/` runs the `tct mcp` facade against a real daemon (its `daemon_home` fixture comes from `tests/daemon/conftest.py`): tools, resources, both subscription eras, the egress row of `doc_text`, an import-hygiene test and a startup-time gate. An SDK bump must keep `tests/mcp` green first, since the 2025-11-25 `resources/subscribe` handler uses a private SDK hook. The throwaway proof-of-concept code (`spikes/`) was deleted from `develop`; it stays at the tag `g0-spikes`. The scanner tests build trees and fake file systems, clouds and crashes with `tests/support/scan.py`: `install` replaces `telcontar.core.commands.scan.HANDLER_FACTORY`, which builds the `scan` job handler, and `CrashAt` raises a `BaseException` at a named durable boundary to simulate a process kill. Its `scan()` and `scan_result()` run without the L1 pre-qualification unless you pass `prequalify=True`; `tests/support/prequal.py` builds docx, xlsx and pptx files, PDFs and `.eml` files from bytes inside the test, so nothing binary is committed.

**Embedded runtime tests.** `tests/agent/` runs the runtime against `tests/support/fake_llm.py`, a local OpenAI-compatible provider; its `conftest.py` refuses any socket to a non-loopback address, and `tests/conftest.py` sets `PYTHON_KEYRING_BACKEND` to the failing backend for every test (use `InMemoryKeyring` when a test needs keys). `tests/agent/test_contract.py` pins `pydantic-ai-slim` exactly, so run `tests/agent` first on a bump. See [Testing & validation](v2/specs/testing-validation.md#fake-provider-and-runtime-tests-phase-37-al3a).

**Graph engines.** The knowledge graph runs on `relate-db` (a dependency) or LadybugDB (the `ladybug` extra, also in the `dev` and `test` groups). `tests/core/test_graph_engines.py` runs one contract suite on both; a test skips when an engine is not installed, unless `TCT_REQUIRE_GRAPH_ENGINES=1` is set, which turns the skip into a failure (both CI workflows set it). On Windows ARM64, uv builds the `relate-db` sdist, so the machine needs Rust and LLVM (`ci-windows.yml` installs them). See [Testing & validation](v2/specs/testing-validation.md#graph-engines-phase-34-ai1).

**Phase 29 acceptance.** `tests/journeys/test_phase29_acceptance.py` runs one journey per corpus: copy, first scan with the product L1 hook, quiet rescan, seeded mutations (`benchmarks/corpusgen/mutate.py`), rescan, compare every path with the oracle, then set `state.db` aside and rebuild. The three S corpora (`sirh`, `household`, `labo`) are committed under `tests/fixtures/corpora/` and run in the default suite. The `sirh` M journey comes from `benchmarks/.cache` (generated on first use) and is marked `slow`: run it with `uv run --group test pytest -m slow -k phase29` (about 45 s locally). `ci.yml` does not run `-m slow` and no scheduled workflow exists. `tests/journeys/conftest.py` moves HOME, USERPROFILE, the XDG variables and APPDATA/LOCALAPPDATA into a fake home and checks after each journey that nothing named telcontar appears there and that the real `~/.telcontar` and platform data folder are unchanged; there is no session-wide guard. `tests/core/test_scan_crash_points.py` kills a scan at each of 38 durable boundaries, restarts with a new engine and a new `RoutingJobStore`, resumes under the same job id and compares with an uninterrupted run. `tests/core/test_record_store_properties.py` holds the Hypothesis properties of the record store (compaction, a torn tail, an interrupted compaction).

**Convention:** Each test module maps to one source module. When adding a new module, add its test module under the matching `tests/` sub-directory (for example `tests/core/test_<module>.py`) — `/test-select` picks it up automatically (full-suite-by-default below ~120s, falling back to same-named-file matching above that; no hand-maintained table to update).

### Synthetic corpus factory

`benchmarks/corpusgen/` generates synthetic document corpora with ground truth. Its writer libraries are in the `corpus` dependency group, which the `dev` and `test` groups include.

| Corpus | Sizes |
|---|---|
| `sirh` | `S`, `M`, `L` |
| `household` | `S`, `M` |
| `labo` | `S`, `M` |

`S` is 150 documents, `M` 2,000 and `L` 10,000.

```bash
uv run python -m benchmarks.corpusgen --corpus sirh --size M
```

| Flag | Effect |
|---|---|
| `--corpus` | Corpus to generate (required) |
| `--size` | `S` (default), `M` or `L` |
| `--seed` | Random seed (default 42) |
| `--out DIR` | Write to `DIR/<corpus>-<size>/` instead of the cache |
| `--force` | Rebuild even if up to date |
| `--jobs N` | Number of rendering processes (default 1) |
| `--manifest-only` | Ground truth only, no files (so no real hashes) |
| `--update-fixtures` | Rewrite the committed S corpus (`S` only; not with `--out` or `--manifest-only`) |

A generated corpus is a directory holding `tree/` (the documents) and `ground_truth.json.gz`. The `S` corpus of each of the three is committed under `tests/fixtures/corpora/<corpus>-S/`. A request with the same seed and generator version returns that committed copy as it is, unless `--out`, `--force` or `--manifest-only` is given. Anything else goes to `benchmarks/.cache/corpora/<corpus>-<size>-s<seed>/` (gitignored; `--manifest-only` adds a `-manifest` suffix) and is rebuilt when the generator or its writer libraries change.

After a change to the generator, rewrite each affected committed corpus with `--update-fixtures`: the default suite checks that a fresh generation matches the committed bytes (that check is skipped under zlib-ng).

Treat a generated or committed corpus as read-only. Tests copy it with `copy_corpus` (`tests/support/corpora.py`) before changing it; it also restores the empty folders and modification times that git does not keep.

**Mutations.** `mutate` applies seeded changes (move, rename, modify, delete, copy, add, ignore) to a working copy, and records the state each file must then have:

```bash
uv run python -m benchmarks.corpusgen.mutate <corpus dir> <work tree>
```

The work tree is created from the corpus if it does not exist; an existing one must still match the ground truth. Options are `--seed` (default 1), `--set` (`default`, `relocations` or `contents`), `--out` (default `<work tree>.expected_states.json`; an existing file is never replaced) and `--force`, which allows a work tree inside the committed or cached corpora.

**Hostile file names.** Names that a portable tree cannot hold (over-long paths, forbidden characters, reserved names and so on) are never committed. `apply_hostile_overlay(tree, truth)` in `benchmarks/corpusgen/hostile.py` creates them in a working copy, on POSIX only.

The factory's tests are in `tests/corpusgen/`; its slow ones run with `-m slow`.

**Status benchmark and golden files.** `uv run python -m benchmarks.run status` checks the file axis against the mutation oracle on the S corpora and writes `benchmarks/reports/status-<date>.md` (gitignored); it exits 1 below 100 %, and runs from a source checkout only because it imports `tests/support`. The human output of the Phase 30 CLI journeys is compared with `tests/journeys/golden/*.txt`; after a deliberate output change, run `TCT_UPDATE_GOLDEN=1 uv run pytest tests/journeys -k phase30` and review the diff before committing. The goldens are Linux output, so those journeys do not run on the Windows CI.

**Graph and dialogue benchmarks (Phase 34).** `uv run python -m benchmarks.run graph [--size S|M|L] [--engine relate|ladybug|both]` measures rebuild time, query latency and peak memory of each graph engine on `sirh` (default `M`) and exits 1 when a budget fails. `uv run python -m benchmarks.run dialogue [--size S|M|L]` scores a model-free asker on the question set of the ground truth and exits 1 below 90 % correct or cited, or on any superseded citation. Both write to `benchmarks/reports/` (gitignored), run from a source checkout only (they import `tests/support`), and should not run next to the test suite. The Phase 34 acceptance (`tests/journeys/test_phase34_acceptance.py`) runs S on Relate in the default suite; the LadybugDB variant and every M scenario are `slow` (`-m slow`). See [Testing & validation](v2/specs/testing-validation.md#graph-benchmark-phase-34-ai7).

---

## ROADMAP conventions

Items in `ROADMAP.md` must use the checkbox + label format so `/dev-pipeline` detects them:

```markdown
- [ ] X1 · Short description of the item
```

If an item depends on a later-listed item, annotate it:

```markdown
- [ ] C3 · execute_plan — ... (requires: C5)
```

`/dev-pipeline` handles prerequisite inversion automatically.

---

## Documentation

Docs are built with MkDocs Material and deployed to GitHub Pages on every push to `main`.

```bash
# Local preview
uv run --group docs mkdocs serve

# Build (strict — fails on warnings)
uv run --group docs mkdocs build --strict
```

Every page under `docs/` needs an entry in the `nav:` of `mkdocs.yml` (only `ROADMAP-ARCHIVE.md` is excluded), or the strict build fails. The 1.x pages live on the `maint/1.x` branch.

The `doc-keeper` agent updates `docs/**` and `README.md` at the end of each feature implementation step. Do not manually update docs for feature changes — run `/dev-pipeline` and let `doc-keeper` handle it.

---

## Safety constraints for contributors

These are non-negotiable and enforced in code:

1. **No deletion.** Only two modules may delete: `telcontar/core/repository/purge.py` (the user's `tct purge` of the trash) and `telcontar/install/uninstall.py` (what `tct install` wrote, and the data folder on `tct uninstall --all`). `tests/core/test_no_delete.py` is an AST check over `telcontar/` that fails on `unlink`, `rmtree`, `remove`, `rmdir` or `shutil.move` anywhere else; `tests/core/test_no_registry_delete.py` does the same for registry keys (`delete_tree`, `DeleteKey`; only `install/uninstall.py` and the `winregistry` seam may name them). A removed document goes to the trash through a plan's `trash` operation.
2. **No overwrite.** Use the collision checks of `telcontar.core.safety.collisions` and check again at apply time. Create files with `open(..., "xb")` or `os.link`; never rely on `os.rename`, which overwrites silently on POSIX.
3. **Every file change goes through a plan**, and the executor journals each operation (`.tct/journal/undo/<plan_id>.jsonl`, flushed and `fsync`ed) before the next. Keep that order if you add an operation.
4. **Path confinement.** Every path from a caller goes through `confine()` (`telcontar.core.safety.confinement`): no `..`, no escape through a link, no write into `.tct/` except `.tct/notes/`.
5. **The user decides.** Undo, restore, purge, approving a plan or a policy and raising trust are refused to `mcp:*` actors (`CallContext.require_user` and its relatives). Do not add an MCP tool for them.
6. **Untrusted content.** Document text reaches a model only through `doc.text`, after the egress and sensitivity checks, inside the injection delimiter (`wrap_untrusted`).
7. **User state.** Only `telcontar.core.home` reads `TCT_HOME`, calls `platformdirs`, or calls `Path.home()` (`user_home()`). Tests isolate user state through the autouse `TCT_HOME` fixture of `tests/conftest.py`; a path that bypasses `telcontar.core.home` would leak into the real data folder.
