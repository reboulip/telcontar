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

Run the CLI from the clone with `uv run tct ...`. The tests need no model and no key.

To try a runtime by hand, point `TCT_HOME` at a scratch folder first, then run `uv run tct setup`. Your real settings and bases stay apart. See [Configuration](../getting-started/configuration.md).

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

### Pre-commit hooks

`.pre-commit-config.yaml` runs on `git commit`: ruff (format and `check --fix`), mypy, ty, and hygiene checks (trailing whitespace, end-of-file newline, merge-conflict markers, large files, TOML and YAML syntax).

- A hook that modifies a file fails that run. Review the diff, stage it again and commit again.
- mypy and ty check the whole project, not only the changed files.
- The Python hooks run through `uv run`, so they use the versions pinned in `uv.lock`.
- pytest is not a hook: the suite is too slow. `/test-select` runs before each commit, and CI on every PR.

### Views

The view pages (MCP Apps and the local browser pages) are Preact sources in `views/`. The built pages are committed in `telcontar/web/views/`, so you need Node only to change a view (CI uses Node 22):

```bash
npm --prefix views ci
npm --prefix views test        # component tests, both transports
npm --prefix views run build   # rewrites telcontar/web/views/*.html: commit the result
```

- **A page** is a folder of `views/` with an `index.html`: `plan`, `taxonomy`, `review`, `bundle`, `subgraph`, `dashboard` and `app`. The build writes `telcontar/web/views/<page>.html`.
- **A view** is a page named in `VIEWS` (`telcontar/core/views.py`), which declares what it may load and do. The MCP server registers it as `ui://tct/<page>`, with its app-only tool `view_<page>`.
- **`app`** is the shell of `tct app`, not a view: it has no MCP resource and no tool. Its screens are listed in `views/app/screens.js`. It uses only the `appTransport` of `views/shared/adapter.js`, no MCP SDK.
- **Strings** are in `views/shared/strings/<area>.{en,fr,de}.json`. `tests/web/test_catalogues.py` checks them, and the three-language tables of `telcontar/mcp/strings.py`.

`.github/workflows/views.yml` runs the three steps and fails when a committed page differs from a rebuild. It runs on pull requests to `main`, by hand, and on pushes to `develop` or `feat/**` that touch the views.

`tests/journeys/test_views.py` opens the local page in a real browser through Playwright: the `chromium` on `PATH`, else an installed Chrome. It is skipped without a browser, unless `TCT_REQUIRE_BROWSER` is set (CI sets it).

### Windows packages

`.github/workflows/windows-build.yml` builds the Windows packages on `windows-latest` (x64) and `windows-11-arm` (ARM64):

1. PyInstaller makes a one-folder bundle (`packaging/windows/telcontar.spec`) with one console program, `tct.exe`. The `[local]` extra ships in it; the dev group does not.
2. `packaging/windows/smoke_test.py` runs the bundle: version, `init`, `scan`, `status`, `rebuild --graph`, an MCP handshake, `tct setup` against a fake model, `tct analyze --run` where that model calls a tool, and the skills.
3. The bundle becomes a zip and a per-user MSI (`packaging/windows/telcontar.wxs`, WiX 7.0.1 as a `dotnet tool`; the MSI version comes from `packaging/windows/version.py`), with a CycloneDX SBOM of the build environment.
4. `packaging/windows/msi_check.ps1` installs the MSI, checks it, upgrades it with a `tct mcp` left open, checks that the app opens again, and uninstalls it: nothing may stay behind.
5. A last job packs the Claude Desktop extension from both zips (`packaging/windows/mcpb/manifest.json`, `@anthropic-ai/mcpb`).

Every file gets a `.sha256` and a build provenance attestation.

- **Test a branch:** Actions → Windows build → Run workflow.
- **Rehearse a release:** Actions → Release → Run workflow, with `dry_run` ticked (the default). It builds, checks and attests everything, and skips the GitHub Release and PyPI.
- **Check the freeze on Linux:** the spec also builds there.

    ```bash
    uv sync --no-default-groups --group build --extra local
    uv run --no-sync pyinstaller --noconfirm packaging/windows/telcontar.spec
    uv run --no-sync python packaging/windows/smoke_test.py dist/telcontar
    ```

If you add a package that ships data files, loads plugins by name or is imported dynamically, add it to the `collect` list of the spec. The smoke test finds a missing import only when its commands touch it.

!!! warning "Windows-only parts: checked in CI dry runs only"
    GitHub's Windows runners run as administrators. The check on a clean Windows 11 machine with a standard user is gate G5, still open. Until then, these parts are not proven on a real PC:

    - the right-click verbs (`telcontar/install/explorer.py`): tested on an in-memory registry and under a disposable key of the real one (`tests/install/test_explorer_windows.py`), not in the Explorer of Windows 11;
    - the MSI as a standard user, and its uninstall custom actions `StopDaemon` and `RemoveIntegrations` ([as built](v2/specs/integration-deployment.md#tct-uninstall-all));
    - the registry source and the owner check of the machine policy (`tests/core/test_machine_policy_windows.py`, under a test key, never the real HKLM);
    - Claude Desktop installing the `.mcpb` extension.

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

Example: `feat: add the kb.duplicates command`

---

## Workflow automation

These Claude Code skills and agents run the development workflow:

| Tool | Purpose |
|---|---|
| `/dev-pipeline` | Runs a sprint: reads `ROADMAP.md` and implements its items on a `feat/` branch |
| `/test-select` | Runs the smallest useful set of tests for the current changes; call it before every commit |
| `doc-keeper` agent | Updates the docs from each wave of changes, in one docs-only commit at the end of the sprint |
| `feature-forecast` agent | Reads the code for the next roadmap item in the background |

---

## Writing tests

```bash
uv run --group test pytest -q                  # full suite, without the `slow` tests
uv run --group test pytest -n auto --dist worksteal  # the same, on every processor, as CI does
uv run --group test pytest tests/core/test_scan_crash_points.py  # one module
uv run --group test pytest -m slow             # only the `slow` tests
uv run --group test pytest tests/mcp -m slow   # the MCP startup gate and the SDK 1.x client test
uv run --group test pytest --cov --cov-report= # with coverage, as CI does
uv run --group test coverage report --fail-under=85
uv run --group test coverage report --include="telcontar/core/*" --fail-under=90
```

The full suite takes about 8 minutes with `-n 2` on two cores (2,996 tests, measured 2026-12-25), and about 18 without it. `slow` marks a test on a medium or large corpus, or a long scenario; `ci.yml` does not run them. The strategy and what each suite proves are in [Testing & validation](v2/specs/testing-validation.md).

**Conventions**

- One test module per source module: `telcontar/core/<module>.py` has `tests/core/test_<module>.py`. `/test-select` finds it by its name.
- CI runs the tests in parallel (`pytest-xdist`). A test must not depend on another, and the values of a `parametrize` must be the same at each run: give `ids` to a value made from the time or at random.
- An MCP test reaches the facade with `in_memory(...)`. Use `server_params(...)`, the real `tct mcp` process, only to test the process itself (`tests/mcp/conftest.py`).
- `pytest-asyncio` runs in `auto` mode: write `async def test_...` with no mark.
- Shared helpers are in `tests/support/`.
- CI requires 85 % coverage overall and 90 % for `telcontar/core`. The daemon and the MCP facade run in child processes and are counted too. `telcontar/daemon/_win32.py` is left out.

### Isolation from your real settings

`tests/conftest.py` protects your machine for every test:

- `TCT_HOME` points at a temporary folder;
- `TCT_IN_PROCESS=1` runs the core in the test process, with no daemon;
- `PYTHON_KEYRING_BACKEND` is a backend that fails. A test that needs keys uses `InMemoryKeyring`.

`tests/journeys/conftest.py` also moves the home and app-data folders into a fake home, and checks after each journey that nothing of telcontar appeared there or in your real data folder. No such check covers the whole session, so a change that adds a path under the home folder needs a check by hand.

### Test folders

| Folder | Tests |
|---|---|
| `tests/core/` | the core library |
| `tests/daemon/` | the daemon itself, with a real process |
| `tests/contract/` | one suite on both clients, `InProcessClient` and `DaemonClient` |
| `tests/mcp/` | `tct mcp` against a real daemon |
| `tests/cli/`, `tests/web/`, `tests/install/` | the command line, the web server, the installer |
| `tests/agent/` | the embedded runtime, against a fake model provider |
| `tests/journeys/` | acceptance journeys, one file per roadmap phase, and the views in a browser |
| `tests/corpusgen/`, `tests/benchmarks/`, `tests/packaging/` | the corpus factory, the benchmarks, the packaging scripts |

**Daemon tests.** The `daemon_home` fixture (`tests/daemon/conftest.py`) unsets `TCT_IN_PROCESS`, uses a short temporary `TCT_HOME` and kills the daemon at the end. The path is short because a Unix socket path is limited to about 100 bytes. A test that must not see the file watcher sets `[daemon] watch = false`.

**MCP tests.** An SDK bump must keep `tests/mcp` green first: the 2025-11-25 `resources/subscribe` handler uses a private hook of the SDK. `tests/mcp/test_sdk_v1_client.py` runs an SDK 1.30 client from its own environment (`tests/mcp/client_v1/`), so it needs `uv` and the network.

**Embedded runtime tests.** `tests/support/fake_llm.py` is a local OpenAI-compatible provider. Any socket to another machine is refused. `tests/agent/test_contract.py` pins the exact version of `pydantic-ai-slim`: run `tests/agent` first when you change it. See [Testing & validation](v2/specs/testing-validation.md#fake-provider-and-runtime-tests).

**Scanner tests.** `tests/support/scan.py` builds trees, fake file systems, fake cloud files and crashes: `install` replaces the scan's handler factory, and `CrashAt` stops a scan at a named boundary, like a process kill. Its `scan()` skips the L1 pre-qualification unless you pass `prequalify=True`. `tests/support/prequal.py` builds Office, PDF and `.eml` files from bytes, so no binary file is committed.

**Graph engines.** `tests/core/test_graph_engines.py` runs one suite on both engines, `relate-db` and LadybugDB. A test skips when its engine is not installed, unless `TCT_REQUIRE_GRAPH_ENGINES=1` is set (CI sets it). See [Testing & validation](v2/specs/testing-validation.md#graph-engines).

**Golden files.** The output of the CLI journeys is compared with `tests/journeys/golden/*.txt`. After a deliberate change, run `TCT_UPDATE_GOLDEN=1 uv run pytest tests/journeys -k phase30` and review the diff. The files are Linux output, so these journeys do not run on Windows.

### Windows CI

`.github/workflows/ci-windows.yml` runs the core, daemon, MCP, contract, web and agent suites on x64 and ARM64, then a smoke test. The core and the daemon have Windows-only code (named pipe, WMI launch, job objects, registry) that Linux cannot exercise. It runs on pull requests to `main`, by hand, and on pushes to `develop` or `feat/**` that touch this code.

### Dependencies

- Run `uv lock` after a dependency change and commit the result. The lock also covers Windows ARM64 (`[tool.uv] required-environments`).
- One constraint keeps the ARM64 install possible: `aiofile<3.14` (later versions need a Rust build of `caio`).
- `openai` is a dependency without its `[openai]` extra, which pulls `tiktoken`, with no ARM64 wheel.
- On Windows ARM64, uv builds `relate-db` from source: the machine needs Rust and LLVM.

At each new release of these two, look again at what they made us accept:

- **`mcpb` packer:** 2.1.2 asks for versions of `zod` and `tmp` that have advisories. The `overrides` of `packaging/windows/mcpb-tools/package.json` force fixed ones. Remove them when a release of `mcpb` no longer needs them.
- **MCP SDK v2:** our workarounds (error codes, subscriptions, approval path, startup). Keep their list current (D-02).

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

A generated corpus is a folder with `tree/` (the documents) and `ground_truth.json.gz`.

- The three `S` corpora are committed under `tests/fixtures/corpora/<corpus>-S/`. A request with the same seed and generator version returns that copy, unless you give `--out`, `--force` or `--manifest-only`.
- Any other corpus goes to `benchmarks/.cache/corpora/<corpus>-<size>-s<seed>/` (gitignored; `--manifest-only` adds `-manifest`). It is rebuilt when the generator or its writer libraries change.

After a change to the generator, rewrite each affected committed corpus with `--update-fixtures`: the default suite checks that a fresh generation matches the committed bytes (that check is skipped under zlib-ng).

Treat a generated or committed corpus as read-only. Tests copy it with `copy_corpus` (`tests/support/corpora.py`) before changing it; it also restores the empty folders and modification times that git does not keep.

**Mutations.** `mutate` applies seeded changes (move, rename, modify, delete, copy, add, ignore) to a working copy, and records the state each file must then have:

```bash
uv run python -m benchmarks.corpusgen.mutate <corpus dir> <work tree>
```

The work tree is created from the corpus if it does not exist; an existing one must still match the ground truth.

| Flag | Effect |
|---|---|
| `--seed` | Random seed (default 1) |
| `--set` | `default`, `relocations` or `contents` |
| `--out` | Where the expected states go (default `<work tree>.expected_states.json`; an existing file is never replaced) |
| `--force` | Allow a work tree inside the committed or cached corpora |

**Hostile file names.** Names that a portable tree cannot hold (over-long paths, forbidden characters, reserved names and so on) are never committed. `apply_hostile_overlay(tree, truth)` in `benchmarks/corpusgen/hostile.py` creates them in a working copy, on POSIX only.

The factory's tests are in `tests/corpusgen/`; its slow ones run with `-m slow`.

### Benchmarks

```bash
uv run python -m benchmarks.run <name> [options]
```

`<name>` is `status`, `tier0`, `graph`, `dialogue`, `ventilation`, `capitalisation`, `bundles` or `compare`. The benchmarks run from a source checkout only. The first four write a report to `benchmarks/reports/` (gitignored) and exit 1 when a target is missed; the other four print JSON. Do not run them next to the test suite.

What each one measures, its options and its targets: [Testing & validation](v2/specs/testing-validation.md#benchmarks).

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

Backlog items have no checkbox. They sit under the heading of their type, and keep their label when they move
into a phase:

```markdown
- BL7 · Short description of the item
```

The maintainer decides on a private page. `scripts/roadmap_sync.py` compares it with `ROADMAP.md`.

---

## Documentation

Docs are built with MkDocs Material and deployed to GitHub Pages on every push to `main`.

```bash
# Local preview
uv run --group docs mkdocs serve

# Build (strict — fails on warnings)
uv run --group docs mkdocs build --strict

# Then check that every page links to its three languages
uv run python scripts/check_docs_languages.py site
```

Every page under `docs/` needs an entry in the `nav:` of `mkdocs.yml` (only `ROADMAP-ARCHIVE.md` is excluded), or the strict build fails.

**Translations.** The home page, `getting-started/`, `user-guide/` and `reference/` exist in French and German: `page.fr.md` and `page.de.md` beside `page.md` (`mkdocs-static-i18n`). English is the source: change the three files together. A page without a translation is shown in English. A translated heading that other pages link to keeps the English anchor (`## Les plans {#plans}`). The developer pages stay in English. On the reference pages the code spans (tools, parameters, codes) are the same in the three languages: `tests/packaging/test_docs_languages.py` checks it.

In a sprint, the `doc-keeper` agent updates `docs/**` and `README.md` for the changed features. `CLAUDE.md` says which page owns which topic.

---

## Safety constraints for contributors

These are non-negotiable and enforced in code:

1. **No deletion.** Only two modules may delete: `telcontar/core/repository/purge.py` (the user's purge of the trash: `tct purge`, or the app's `trash.empty_old`) and `telcontar/install/uninstall.py` (what `tct install` wrote, and the data folder on `tct uninstall --all`). A removed document goes to the trash through a plan's `trash` operation. Two tests read the source and fail on a deletion elsewhere:
    - `tests/core/test_no_delete.py`: `unlink`, `rmtree`, `remove`, `rmdir`, `shutil.move`;
    - `tests/core/test_no_registry_delete.py`: `delete_tree`, `DeleteKey`, allowed only in `install/uninstall.py` and the `winregistry` module.
2. **No overwrite.** Use the collision checks of `telcontar.core.safety.collisions` and check again at apply time. Create files with `open(..., "xb")` or `os.link`; never rely on `os.rename`, which overwrites silently on POSIX.
3. **Every file change goes through a plan**, and the executor journals each operation (`.tct/journal/undo/<plan_id>.jsonl`, flushed and `fsync`ed) before the next. Keep that order if you add an operation.
4. **Path confinement.** Every path from a caller goes through `confine()` (`telcontar.core.safety.confinement`): no `..`, no escape through a link, no write into `.tct/` except `.tct/notes/`.
5. **The user decides.** Undo, restore, purge, approving a plan or a policy and raising trust are refused to `mcp:*` actors (`CallContext.require_user` and its relatives). Do not add an MCP tool for them.
6. **Untrusted content.** Document text reaches a model only through `doc.text`, after the egress and sensitivity checks, inside the injection delimiter (`wrap_untrusted`).
7. **User state.** Only `telcontar.core.home` reads `TCT_HOME`, calls `platformdirs`, or calls `Path.home()` (`user_home()`). Tests isolate user state through the autouse `TCT_HOME` fixture of `tests/conftest.py`; a path that bypasses `telcontar.core.home` would leak into the real data folder.
