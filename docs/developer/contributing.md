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

For dev, configure your LLM endpoint either by running `telcontar` once (setup wizard) or by placing a project-local `.env` file with `LLM_BASE_URL` and `LLM_API_KEY`. See [Configuration](../getting-started/configuration.md) for the full reference.

---

## Toolchain

| Tool | Purpose | Command |
|---|---|---|
| **ruff** | Lint + format | `uv run ruff check .` / `uv run ruff format .` |
| **mypy** | Type checking (CI gate) | `uv run mypy host server config telcontar` |
| **ty** | Type checking (fast local check) | `uv run ty check host server config telcontar` |
| **pytest** | Tests | `uv run --group test pytest` |
| **pre-commit** | Runs the above on `git commit` | `uv run pre-commit run --all-files` |
| **mkdocs** | Docs (local preview) | `uv run --group docs mkdocs serve` |

Run all checks before opening a PR:

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy host server config telcontar && uv run ty check host server config telcontar && uv run --group test pytest -q
```

### Windows bundle

The release workflow builds a standalone Windows zip with PyInstaller (`packaging/windows/telcontar.spec`, run by `.github/workflows/windows-build.yml`). The spec also builds on Linux, which is enough to check the freeze logic locally:

```bash
uv sync --group build
uv run pyinstaller --noconfirm packaging/windows/telcontar.spec
uv run python packaging/windows/smoke_test.py dist/telcontar
```

It is a one-dir build with two executables: `telcontar.exe` (windowed, what users double-click) and `telcontar-cli.exe` (console). A windowed exe has no stdio, so the host starts its MCP server subprocess through the console exe with the hidden `--mcp-server` flag (`host.agent._server_command`). If you add a package that ships data files, loads plugins by name, or is imported dynamically, add it to the `collect` list in the spec — the smoke test catches a missing import only if the server path touches it. Run **Actions → Windows build → Run workflow** to test a branch without tagging.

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
`uv.lock` — never a separately-managed version. Vendored assets
(`host/web/assets/`) are excluded from the hygiene hooks so they stay
byte-identical to upstream.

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
uv run --group test pytest tests/test_plan.py  # single module
uv run --group test pytest -m slow             # only the `slow` tests
```

The full default suite takes about 160-180 s (1388 tests).

`testpaths` is `tests`, so a bare `pytest` never collects code outside it. Tests marked `slow` (medium/large corpus or long scenarios) are deselected by default.

**2.x tests** (for the `telcontar/` package) go in `tests/core/`, `tests/contract/`, `tests/journeys/`, with shared helpers in `tests/support/`. An autouse fixture in `tests/conftest.py` points `TCT_HOME` at a temporary directory for every test, so 2.x code never touches real user state. A Windows job (`.github/workflows/ci-windows.yml`, `windows-latest`) runs `tests/core` and `tests/contract` on pull requests to `main`, on pushes to `develop` and by hand, because the 2.x core has Windows-only code paths that the Linux job cannot exercise. Throwaway proof-of-concept code lives in `spikes/`, outside the test suite; its rules are in `spikes/README.md`. The scanner tests build trees and fake file systems, clouds and crashes with `tests/support/scan.py`: `install` replaces `telcontar.core.commands.scan.HANDLER_FACTORY`, which builds the `scan` job handler, and `CrashAt` raises a `BaseException` at a named durable boundary to simulate a process kill. Its `scan()` and `scan_result()` run without the L1 pre-qualification unless you pass `prequalify=True`; `tests/support/prequal.py` builds docx, xlsx and pptx files, PDFs and `.eml` files from bytes inside the test, so nothing binary is committed.

**Phase 29 acceptance.** `tests/journeys/test_phase29_acceptance.py` runs one journey per corpus: copy, first scan with the product L1 hook, quiet rescan, seeded mutations (`benchmarks/corpusgen/mutate.py`), rescan, compare every path with the oracle, then set `state.db` aside and rebuild. The three S corpora (`sirh`, `household`, `labo`) are committed under `tests/fixtures/corpora/` and run in the default suite. The `sirh` M journey comes from `benchmarks/.cache` (generated on first use) and is marked `slow`: run it with `uv run --group test pytest -m slow -k phase29` (about 45 s locally). `ci.yml` does not run `-m slow` and no scheduled workflow exists. `tests/journeys/conftest.py` moves HOME, USERPROFILE, the XDG variables and APPDATA/LOCALAPPDATA into a fake home and checks after each journey that nothing named telcontar appears there and that the real `~/.telcontar` and platform data folder are unchanged; there is no session-wide guard. `tests/core/test_scan_crash_points.py` kills a scan at each of 38 durable boundaries, restarts with a new engine and a new `RoutingJobStore`, resumes under the same job id and compares with an uninterrupted run. `tests/core/test_record_store_properties.py` holds the Hypothesis properties of the record store (compaction, a torn tail, an interrupted compaction).

**Patterns in use:**

- Server tool tests (`test_tools_*.py`) use `tmp_path` (pytest fixture) for isolation — no real `.env` needed
- Host/agent tests (`test_host.py`) mock the MCP `ClientSession` and `AsyncOpenAI` client
- Registry/journal tests exercise the in-memory classes and file persistence directly
- `test_e2e_toolchain.py` is a cross-module end-to-end integration suite: no LLM, it drives the real server tool implementations against a seeded fixture directory through the full lifecycle (`list_dir` → `read_file`/`extract_text` → `compute_checksum` → `record_document` → `propose_*` → `review_plan` → `approve_plan` → `execute_plan` with registry reconcile → `undo_last` → `write_index`/`write_summary`), asserting real file-I/O effects. This is an intentional exception to the one-module-per-test convention below.
- `test_web_ui.py` drives the NiceGUI web UI through a real headless page render, using NiceGUI's `user` test fixture (`nicegui.testing.user_plugin`, enabled via `addopts` in `pyproject.toml`'s `[tool.pytest.ini_options]`, plus `main_file = "host/web/main.py"` marking that module as NiceGUI's testing entry point). This is a narrower, non-Selenium fixture — no extra dependency, since `nicegui.testing` ships inside `nicegui`, already a runtime dependency. Everything the web UI's underlying logic needs to prove (approval/cost future resolution, ledger threading, step open/close, etc.) stays covered NiceGUI-free elsewhere (`test_web_session.py`, `test_host_format.py`, `test_host_paths.py`); this file only asserts that a page renders what the session data says and that a click/interaction wires through to the right session call. The module docstring documents five hard-won gotchas (runpy double-module patching — test seams must live in `host/web/session.py`, never `host/web/main.py`, since the `user` fixture runpy-executes the latter as a second module object; `sys.modules['__main__']` eviction between tests; dialog visibility-after-close; the render-poll-interval-vs-assertion-retry-budget race, addressed by `host.web.session.REFRESH_INTERVAL`; and a `.mark("...")` naming convention) — read it before adding more tests here.

**Convention:** Each test module maps to one source module. When adding a new module, add `tests/test_<module>.py` — `/test-select` picks it up automatically (full-suite-by-default below ~120s, falling back to same-named-file matching above that; no hand-maintained table to update).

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

The `doc-keeper` agent updates `docs/**` and `README.md` at the end of each feature implementation step. Do not manually update docs for feature changes — run `/dev-pipeline` and let `doc-keeper` handle it.

---

## Safety constraints for contributors

These are non-negotiable and enforced in code:

1. **No delete tool.** The only removal path is quarantine. Do not add a `delete_file` tool.
2. **No overwrite.** `check_no_overwrite` must be called before any rename or move. Do not bypass it.
3. **Journal every destructive op.** `execute_plan` appends to the undo journal before returning. Maintain this invariant if you extend `execute_plan`.
4. **Plan state machine.** Only transition plans via `Plan.transition()`. Do not set `plan.state` directly.
