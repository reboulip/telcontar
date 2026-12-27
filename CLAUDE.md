# CLAUDE.md — Local Directory Organizer (MCP-based)

## Project Overview

A locally-run **knowledge-management engine whose main product is an MCP server** (Telcontar 2.x). Given a *base* (a folder of documents, often dumped in bulk), it scans the files, records each document in a persistent content-addressed repository (`.tct/` in the base), and builds knowledge on top: identity and pre-qualification (L0–L1), model analysis (L2), a knowledge graph with concepts, knowledge units and contradictions (L3–L4), duplicates and versions, a taxonomy with placement, and an overall identity sheet. It organises the tree through **plans** (rename / move / archive, applied only with approval, journalled, reversible) and **never deletes** (a trash that `tct purge` alone empties). Everything stays local; only the content and metadata a model needs leave the machine, under an egress and sensitivity policy. Everything domain-specific (document types, entity and role model, extraction guardrails, naming, taxonomy templates) lives in a declarative **profile** (Markdown with a YAML header; `telcontar/profiles/`).

Intelligence comes from an **agentic runtime** that calls the MCP server (Claude Code, Claude Desktop, and four others; `tct install <runtime>` connects them), or from the **embedded runtime** (`tct app`, `tct analyze --run`) on any OpenAI-compatible endpoint, with optional tier-0 local models. The server itself stays deterministic: it persists what the model reasons out.

**Architecture:** one core library, three facades (MCP server, `tct` CLI, local web app) and a per-user local daemon that owns the bases. See below and `docs/developer/v2/`.

## Telcontar 2.x status

2.0.0 was released on 2026-12-24 (Phases 28–38, gates G0 to G5 passed; see `docs/ROADMAP-ARCHIVE.md`). Phases 39 to 41 (2.1.0 to 2.3.0) are archived there too. Open work is in `ROADMAP.md`. Rules:

- **Read `docs/developer/v2/` before any 2.x work** — `index.md` (overview, phase map), `decisions.md` (ADRs), `architecture.md`, and the detailed `specs/*.md` that each ROADMAP item cites. The French functional spec is the Claude Doc <https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q>; requirement IDs (`ARCH-`, `MEC-`, `UC-`, `APP-`, `INT-`, `DEP-`, `Q-`) come from it.
- **Code goes in the `telcontar/` package.** 1.x is no longer maintained (2026-12-24): only the migration of its folders stays (`tct migrate`). Pre-releases (`2.0.0a1`, `2.0.0b1`) go `develop` → `main` as usual.
- **Validation uses synthetic corpora with ground truth only** (`benchmarks/corpusgen/`, `docs/developer/v2/specs/testing-validation.md`) — no real user corpus is available.
- **Tests isolate user state through `TCT_HOME`** (autouse fixture, plus a fake Windows registry and a fake machine policy); the `~/.telcontar` leak rule under "Conventions for Claude" applies to the user data/config dirs.
- Windows-only code (registry, MSI, right-click verbs, uninstall custom actions) is proven only by the CI dry runs (`ci-windows.yml`, `release.yml` with `dry_run`), then by the user at a gate.

## Communication Style

Write all chat replies to the user **in French**, following the principles of **ASD-STE100 Simplified Technical English** applied to French: short sentences, one idea per sentence, active voice, no idioms, no jargon.

Also follow Zinsser's four principles of quality writing:
1. **Simplicity** — strip each sentence to its main parts.
2. **Brevity** — use the fewest words that carry the meaning.
3. **Clarity** — make the point easy to find and easy to understand.
4. **Humanity** — write like a person talking to a person.

This applies to chat replies. It does not require rewriting existing docs/code comments in this style.

## Core Principles

1. **Safety first.** No destructive op runs without an approved plan (initially). Never delete — only quarantine.
2. **Local execution.** All file I/O happens locally; only content/metadata needed for reasoning is sent to the model endpoint.
3. **One language, one toolchain.** Python + uv end to end.
4. **Portable config.** Swap dev ↔ prod by changing base URL + key only.
5. **Auditability.** Every action logged to an undo journal.

## Tech Stack

- **Language:** Python (3.14+)
- **Package/env manager:** uv (`uv tool install`, `uv run`)
- **MCP:** MCP Python SDK (server); the embedded runtime is the client
- **LLM SDK:** openai Python SDK, pointed at an OpenAI-compatible base URL
  - **Prod:** Azure OpenAI GPT-5 (private cloud endpoint)
  - **Dev/test:** GPT-5 via Mammouth API
- **Text extraction:** see `telcontar/core/extraction/` (lxml, openpyxl, xlrd, pypdfium2, in a separate reader process: ADR-42)
- **OS:** Windows first; keep paths cross-platform (pathlib)

## Architecture

> **For any architecture-level, effort-estimate, or "how does X work" question, read `docs/developer/v2/architecture.md`, `docs/developer/v2/decisions.md` (ADRs) and the matching `docs/developer/v2/specs/*.md` first** — they are the maintained source of truth. There is no per-module reference page: read the module docstrings (each module opens with its role and the ADR/requirement it implements) and `docs/developer/v2/specs/`.

### Components

1. **Core library** (`telcontar/core/`) — everything that matters: the command registry and `Engine` (one function per command, shared by every facade), the repository (`.tct/`, records, state index), documents and knowledge levels, plans and approval (`plans/`, `approval.py`, `policy.py`, `decided.py`), safety primitives (`safety/`: path confinement, no-overwrite, injection delimiter, keyring), the egress/sensitivity policy, the knowledge graph (`graph/`), taxonomy and placement, profiles (`profiles/`), jobs, local inference (`inference/`), the machine policy (`machinepolicy.py`) and user config (`userconfig.py`).
2. **Daemon** (`telcontar/daemon/`) — a per-user local process that owns the open bases (locks, jobs, watching). Facades talk to it through `KbClient` (or run in-process in tests).
3. **MCP server** (`telcontar/mcp/`) — `tct mcp` over stdio: tools, resources, prompts, MCP Apps views (`ui://tct/...`).
4. **CLI** (`telcontar/cli/`) — `tct` (typer app in `app.py`, one module per command in `commands/`). `telcontar` is kept as a legacy alias.
5. **Local web app** (`telcontar/web/`, sources in `views/`) — Preact pages served by the daemon on loopback; the same views also run as MCP Apps.
6. **Embedded agent runtime** (`telcontar/agent/`) — chat turns and headless runs against an OpenAI-compatible endpoint (or tier-0 local models).
7. **Installer** (`telcontar/install/`) — `tct setup` wizard, `tct install` / `tct uninstall [--all]` for six runtimes, Explorer right-click verbs, install manifest; Windows packages built from `packaging/windows/`.

### Data flow

```
Runtime (Claude Code, ...) --stdio--> MCP server --+
tct CLI -----------------------------------------+--> daemon (owns the bases) --> core library --> base folder
local web app (loopback) ------------------------+                                 |                 .tct/ records, state.db,
                                                                                    |                 trash, undo journal
                                              LLM endpoint <-- egress/sensitivity policy
```

## Configuration

There is no `.env` file. Settings live in `config.toml` under the local-state root (`TCT_HOME`, else the platform user-data directory; `telcontar/core/home.py` is the only module that reads either). Edit them in the app (`tct app`, Settings), with `tct setup`, or by hand. Secrets (provider API keys) live only in the OS keyring, never in `config.toml`, jobs or logs.

```toml
language = "en"            # en | fr | de
[approval]
mode = "policy"            # always | destructive_only | never | policy
[egress]
mode = "allowed"           # allowed | local_only
local_runtimes = []
[sensitivity]              # per PII class / label: allow | mask | block
[routing]                  # per task: local | runtime
[runtime]
provider = "..."           # embedded runtime provider id
[providers.<id>]           # any OpenAI-compatible endpoint (Azure OpenAI, Mammouth, ...)
```

Swap dev ↔ prod by changing the provider's base URL and key only. A **machine policy** (`/etc/telcontar/policy.toml`, `/Library/Application Support/telcontar/policy.toml`, `<ProgramData>\telcontar\policy.toml`, or `HKLM\Software\Policies\telcontar`; only when owned by an administrator) sets floors, pins and allowlists on top of the user config; a locked value is refused with the error code `policy_locked` (exit 3). A base can ask for stricter approval in its `.tct/kb.toml`, never for less.

## Domain Profiles

Everything domain-specific lives in a profile under `telcontar/profiles/` (Markdown with a YAML header, with inheritance): the document-type vocabulary, the entity/role taxonomy, extraction fields and guardrails, naming conventions, taxonomy templates (`profiles/templates/`). `generic.md` is the default; `is_it_project.md`, `personal_files.md` and `research_papers.md` ship too. A base picks its profile at `tct init`; a user's own profile is a sibling `.md`. Spec: `docs/developer/v2/specs/profiles.md`; schema: `docs/reference/profile-schema.md`; 1.x TOML profiles convert with `tct profile convert`.

## Safety Model

### Approval modes (`[approval] mode`)

| Mode | Description |
|---|---|
| `policy` (default) | A plan runs without approval only when every operation conforms to the policy the user approved; without an approved policy every plan needs approval. |
| `always` | Every plan needs explicit approval. |
| `destructive_only` | Only plans that move, rename, archive, trash or quarantine need approval. |
| `never` | No approval (an explicit choice of the user). |

A base may be stricter than the user, the machine policy stricter than both; never looser. A plan made only of decisions the user already took (validated bundle roles, accepted capitalisation choices) needs no other approval except in `always` mode. Approval and elicitation answers are user-only commands: the model can never answer them.

### Plan → Approve → Execute flow

1. The runtime reads the base (read tools, resources).
2. It proposes a plan (`plan_create`, `placement_plan`, bundles, capitalisation, …).
3. The plan is previewed and checked (`plan.preview`), shown to the user as a view or a diff.
4. On approval (or when policy allows), `plan_apply` executes it; every operation is journalled.
5. `tct undo` / `plan.undo` reverses an applied plan.

### Non-negotiable rules

- **Never delete.** Removal means the trash (`.tct/trash/`); only `tct purge` empties it, on the user's command. `tests/core/test_no_delete.py` guards the code base.
- **Never overwrite.** On a name collision, suffix or skip.
- **Every applied operation is journalled and reversible.**
- Path confinement to the base; content leaves the machine only through the egress and sensitivity policy; the injection delimiter wraps document text given to a model.

## MCP Tools (Server)

The catalogue is large (about forty tools, resources, prompts, skills and MCP Apps views) and changes with the roadmap: **`docs/reference/mcp-tools.md` is the reference** (one heading per tool, with a drift test in `tests/mcp/test_server.py`) and `docs/developer/v2/specs/mcp-surface.md` is the design. Families: read tools (`doc_list`, `doc_text`, `find`, `kb_status`, …), knowledge (`graph_query`, `ku_upsert`, `discovery_*`, …), placement and taxonomy, plans (`plan_create`, `plan_apply`, `plan_amend`, …), policy (`policy_propose`), capitalisation and bundles. **No delete tool exists. Trash only.** Tools that change state carry the matching MCP annotations, and the user-only commands (approval, elicitation answers, policy revoke) are not exposed as tools.

## Outputs

Per base, under `.tct/` (the records are the source of truth; everything else is derived and rebuildable with `tct rebuild`): sharded JSONL records, `state.db` (local index), the graph store, the trash, the undo journal, `notes/` (memory and registers). The identity sheet is the base's root `README.md`. `tct export` writes registers to `.tct/notes/registers/` or into the base by a plan. User-level state (config, daemon, models, install manifest) sits under the local-state root (`TCT_HOME`).

## Project Structure

```
project/
├── CLAUDE.md
├── ROADMAP.md
├── pyproject.toml          # uv-managed; scripts: tct (and the legacy alias telcontar)
├── telcontar/              # the package
│   ├── core/               # core library (commands, repository, plans, graph, safety, policy, ...)
│   ├── daemon/             # local daemon
│   ├── mcp/                # MCP server (stdio)
│   ├── cli/                # tct CLI
│   ├── web/                # local web app server + built views (web/views/*.html)
│   ├── agent/              # embedded runtime
│   ├── install/            # setup wizard, install/uninstall, Explorer verbs
│   ├── plugin/             # Claude plugin and skills files
│   └── profiles/           # shipped profiles
├── views/                  # Preact sources of the views (built to telcontar/web/views/)
├── packaging/windows/      # PyInstaller spec, WiX, MCPB manifest, smoke and MSI checks
├── benchmarks/             # corpusgen (synthetic corpora with ground truth) and benchmark runs
├── tests/                  # core, daemon, mcp, cli, web, install, journeys, packaging, ...
├── docs/                   # user docs, reference, developer/v2 (specs, ADRs)
└── .github/workflows/      # ci, ci-windows, views, release, windows-build, ...
```

> **Note:** a rough map, not authoritative; `docs/developer/v2/architecture.md` is.

## Documentation Ownership

Which doc owns which topic — the `doc-keeper` agent (and anyone editing docs by hand) uses this to route a change to the right page instead of guessing or duplicating content.

| File | Scope |
|------|-------|
| `README.md` | User-facing: what telcontar is, install options, first run, links. |
| `docs/getting-started/*.md` | Installation (packages, verification, uninstall), quickstart, configuration. |
| `docs/user-guide/*.md` | How it works, journeys, runtimes, approval and policy, local inference, enterprise policy, profiles. |
| `docs/index.md` | Docs home page. |
| `docs/reference/mcp-tools.md` | Per-tool reference, one heading per tool (drift test). `profile-schema.md`: the 2.x profile schema. |
| `docs/developer/v2/specs/*.md` | Detailed specs per area, with "as built" blocks for what shipped. Keep them true of the code. |
| `docs/developer/v2/decisions.md`, `architecture.md`, `index.md` | ADRs, target/actual architecture, status and phase map. |
| `docs/developer/security-model.md` | Living security audit and 2.x validation dossier (DEP-06): trust boundaries, threat model, findings register and remediation plan. When a change closes or partially closes a finding, mark the affected remediation item `**[Status — YYYY-MM-DD, see Px #N]**` (Done / Mitigated / Remediated / Partially remediated), strike through the closed portion with `~~...~~` and replace it with what actually changed, then update the state of the finding in its register row (§9.6 or §9.7). Touch only the specific finding a change affects; never rewrite unrelated rows or history. |
| `docs/developer/contributing.md`, `adding-profiles.md` | Contributor workflow and toolchain; writing a profile. |
| New `docs/**/*.md` pages | Create one only when a change introduces a substantial subsystem with no home above. **Every new page needs a `nav:` entry in `mkdocs.yml` in the same edit** — `mkdocs build --strict` (the CI docs gate) fails on any page present on disk but missing from `nav:`. |

Match the existing format of whatever page you're editing. Document only what is true in the code as it stands, not intended or planned behaviour.

## Development Setup

```bash
# Install Python + dev + test deps via uv (one call — see docs/developer/contributing.md
# for why separate `uv sync --group X` calls fight each other instead of adding up)
uv sync --group dev --group test

# Activate the pre-commit hook (one-time per clone)
uv run pre-commit install

# Run the tct CLI
uv run tct --help

# Initialise and scan a folder
uv run tct init "C:\path\to\folder" && uv run tct scan --kb "C:\path\to\folder"

# Run the test suite
uv run --group test pytest -q --tb=short -n 2 --dist worksteal
```

For dev, add a provider in Settings (or `tct setup`) pointing at Mammouth; for prod, at the Azure OpenAI private endpoint. Nothing else changes.

**Git remote access — use HTTPS, not SSH:** `origin` is configured as an SSH remote (`git@github.com:...`), but in this container `~/.ssh` is root-owned and unwritable by the `dev` user, so `known_hosts` can never be populated and any SSH `git pull`/`push`/`fetch` fails with "Host key verification failed" — this is not transient, don't waste a round-trip rediscovering it. Use the HTTPS form instead: `git -c url."https://github.com/".insteadOf="git@github.com:" pull/push/fetch`, or just run the one-off command against `https://github.com/<org>/<repo>.git` directly. HTTPS auth goes through `gh`: `gh auth setup-git` registered `gh auth git-credential` as git's credential helper for github.com (global git config, 2026-11-28). If a push fails with "could not read Username", check `gh auth status` — an invalid token needs `gh auth login` (the user runs it: `! gh auth login`), then re-run `gh auth setup-git` if the helper is missing.

**Toolchain:** ruff (lint + format), mypy (type check, CI gate: `uv run mypy telcontar`), ty (fast local type check: `uv run ty check telcontar`), pytest (tests). All four run in `.pre-commit-config.yaml`; pytest is the exception kept out of the git hook (too slow per-commit) — it's gated instead by `/test-select` before each commit and by CI on every PR. Full reference: `docs/developer/contributing.md`.

**Full test suite runtime:** ~455s (8 min) with `-n 2 --dist worksteal` on two cores, ~1060s (18 min) without, for 2996 tests, slow ones deselected (measured 2026-12-25 — grows as the roadmap adds tests; re-measure occasionally). `/test-select` uses this figure to decide whether to just run the full suite instead of computing a scoped subset — see that skill for the current threshold logic.

## Conventions for Claude / the Agent

- Propose before you execute. Build the full plan, then await approval.
- Never invent a delete capability. The trash is the only removal path (`tests/core/test_no_delete.py`).
- Respect the egress and sensitivity policy for any content that leaves the machine.
- Use pathlib everywhere; keep Windows path handling correct.
- Journal every destructive op so `undo_last` always works.
- Prefer idempotent operations; re-running a plan must not double-apply.
- Any change that introduces a `Path.home()`/`os.path.expanduser`/`platformdirs`-derived path, or a path that touches `~/.telcontar/` or the 2.x user data/config dirs, must be manually verified not to leak into the real user state during a test run (e.g. `ls -la ~/.telcontar/ ~/.local/share/telcontar` before/after `pytest`) as part of that change's own test pass. The global `_isolated_tct_home` autouse fixture in `tests/conftest.py` only sets `TCT_HOME` — a hardcoded `Path.home()` call that bypasses `telcontar.core.home` would leak silently; this class of bug has already happened once in 1.x, via session checkpointing before the isolation fixture existed.

## Branch Model

| Branch | Role | How to merge in |
|--------|------|-----------------|
| `main` | Protected — stable releases only | PR from `develop` or `hotfix/*` only. Never push directly. No squash. |
| `develop` | Integration branch | Direct push allowed. Receives squash-merges from `feat/*` / `fix/*`. |
| `feat/<name>` | One feature / one ROADMAP item | Sub-branch of `develop`. Squash-merge into `develop` when green. |
| `fix/<name>` | Bug fix on develop | Sub-branch of `develop`. Same squash-merge rule. |
| `hotfix/<name>` | Urgent fix on top of `main` | Branch from `main`. PR back to `main` (no squash). Then merge `main` → `develop`. |

### Merge rules
- **Feature/fix branches → `develop`:** local squash-merge (`git merge --squash`), one commit per feature. No PR required.
- **`develop` → `main`:** PR only, **no squash** (full `develop` history preserved on `main`).
- **Hotfix → `main`:** PR only, no squash. Immediately after: merge `main` into `develop`.
- Never push directly to `main`.
- Squash commit message: `<type>: <summary>` (imperative, ≤72 chars).

### Hard rules (all git work, run directly in the main session)
- Never force-push (`--force`, `-f`).
- Never skip hooks (`--no-verify`).
- Never amend a published commit.
- Never commit without being asked to (outside an approved `/dev-pipeline` or `/release` run).

## Releases

Releases are **automated** by `.github/workflows/release.yml`, which triggers on pushing any `v*` tag. To cut a release:

Releases are always tagged on `main`: first merge the `develop` → `main` PR (per the Branch Model), then bump the version and tag.

1. Bump `version` in `pyproject.toml` (PEP 440 — e.g. `1.0.0`, or `0.1.0b2` for a beta), add it at the top of the Version list in `.github/ISSUE_TEMPLATE/report.yml` (`tests/packaging/test_version.py` checks it), write what is new in `packaging/release-notes.md` (the start of the published notes), commit.
   Commit message: `chore: bump version to X.Y.Z (beta)` — drop " (beta)" for a stable release.
2. Push the branch, then push an annotated tag `vX.Y.Z[abrc]N` (e.g. `v0.1.0b2`).

CI then runs `uv build` and creates a GitHub Release with the wheel + sdist attached and auto-generated notes — marked **prerelease** when the tag contains `a`, `b`, or `rc`. It also publishes to PyPI when the `PYPI_ENABLED` repo variable is `true` (otherwise that job is skipped).

- The release workflow calls `.github/workflows/windows-build.yml` (reusable), which builds, for x64 and arm64, a PyInstaller zip and an unsigned per-user MSI (WiX), plus the Claude Desktop `.mcpb` extension, each with a `.sha256`, a CycloneDX SBOM and a provenance attestation; `release.yml` also writes a source SBOM. Check that all of them are attached when verifying the release. Run **Actions → Release → Run workflow** (`dry_run`, default true) to rehearse the whole chain on a branch without publishing.
- **Do NOT** manually `uv build` + `gh release create` — CI does it, and a manual `gh release create` conflicts with the auto-created release ("release with the same tag name already exists").
- To improve the auto-generated notes, run `gh release edit <tag> --notes-file <file>` after the workflow has published.

## Issue Tracking

ROADMAP items that resolve a GitHub issue must tag it inline: `[#N]` at the end of the line (see Phase 39 in `docs/ROADMAP-ARCHIVE.md` for examples). On every push to `main` (i.e. after a develop→main PR or hotfix merges), `.github/workflows/close-resolved-issues.yml` scans ROADMAP.md for `[x]` items carrying an `[#N]` tag and auto-closes the matching issue if still open, with a comment citing the roadmap line and commit SHA. No manual issue-closing should be needed once this convention is followed.

## Workflow Agents

Task orchestration for non-trivial work is delegated to specialized agents and skills; git operations run directly in the main session (see Branch Model's Hard rules).

All seven — `feature-forecast`, `sprint-planner`, `doc-keeper`, `/test-select`, `/gh-issues`, `/release`, and `/dev-pipeline` — are installed globally (`~/.claude/agents/`, `~/.claude/skills/`) — shared across every project on this machine, not telcontar-specific files. They read this file (and `ROADMAP.md`) for telcontar's own conventions (branch model, ROADMAP format, doc ownership, toolchain commands) rather than hardcoding them.

- **`feature-forecast`** (Haiku subagent, background): Pre-reads the codebase for the next ROADMAP item while the current item is being implemented. Invoked automatically by `/dev-pipeline` with `run_in_background: true`.

- **`sprint-planner`** (Opus subagent, xhigh reasoning): Strategic, up-front sprint planner. At the start of a non-trivial sprint, `/dev-pipeline` partitions the in-scope ROADMAP items into feature clusters and spawns one `sprint-planner` per cluster (up to 4, in parallel) to deep-read the code and return a Planning Report — recommended approach/sequencing, cross-cutting decisions, open questions, proposed roadmap adjustments, risks, and a required `Files touched & dependencies` table (`Writes` / `Depends on` / `Notes`) per item. The root unions those tables across clusters to compute the sprint's wave plan, aggregates open questions, asks the user once (consolidated), and writes an uncommitted `sprint-brief.md` (in gitignored `.claude/tmp/dev-pipeline/<slug>/`) that the rest of the sprint follows and that a resumed sprint reuses. Read-only; never edits, never asks the user directly. This replaces the old standalone design-clarification step.

- **`doc-keeper`** (Sonnet subagent): Documentation maintainer. Step 5.5 spawns it in the background on wave 1 and continues that **same** agent for the rest of the sprint (addressed by its persisted agent id — name-addressing was tried and failed), so the two big developer docs are read from cold once per sprint rather than once per wave. It is fired **after** each wave's code-only commit, fire-and-forget — never joined per wave — and its edits land in one docs-only commit at Step 6.5, after the last wave. It is given the wave's diff and the target doc pages, reads narrowly (grep + offset reads on large pages), and makes surgical updates to `README.md` and `docs/**`. Edits docs only — never source, `ROADMAP.md`, or `CLAUDE.md`.

- **`/test-select`**: Select and run the minimal pytest scope for the current branch's changes. Call before every commit. Blocks commit if any test fails.

- **`/dev-pipeline`**: Full sprint orchestrator. Reads `ROADMAP.md`, batches independent unchecked items into dependency-ordered waves, and implements them on a `feat/` branch using the agents above — one commit per wave. Fast-forward-merges into `develop` by default, preserving per-wave commits (squash only on request). Start here when working through the roadmap. (Parallel git worktrees were evaluated and rejected for this repo — see `dev-pipeline/SKILL.md`'s "Why waves and not parallel git worktrees" if this comes up again.) End-of-session improvement reflection is not part of this skill — see `/learn` below.

- **`/gh-issues`**: Triages the open GitHub issue backlog with the user (implement / defer / drop, applying the disposition immediately), then plans *implement* issues into `ROADMAP.md` following the ROADMAP conventions below, and labels/comments each issue in GH. Feeds `/dev-pipeline` — planned issues become roadmap items a later sprint implements.

- **`/release`**: Cuts a release per the Branch Model and Releases sections above — bumps the version, opens the `develop` → `main` PR, waits for CI (fixing any real failure rather than retrying), merges without squashing, tags `main`, and verifies the GitHub Release publishes.

- **`/learn`**: End-of-session reflection, triggered by the user only. Reads the session transcript in a subagent and writes improvement proposals to `~/.claude/pending-improvements/`. Any learning note it produces is rendered in the same run as a permanent one-pager Artifact — no separate `/teach-me-things` step needed any more. Proposals still just wait for `/experience-feedback`. It replaced a global Stop hook that fired too early in a session; never re-wire it as a hook and never run it on your own initiative.

## Roadmap page

The user follows and decides the roadmap on a private page, <https://claude.ai/artifact/SVP9C3KXhKvjWQE1qAaB7f>, not in `ROADMAP.md`. The project skill `/roadmap-sync` keeps the two in line. **Run it:**

- **before** anything that reads `ROADMAP.md` to plan: `/dev-pipeline` (after its Step 0, before its Step 1; then set the phase `active` on the page), `/gh-issues` (before its Step 4), or a question about the backlog or the next sprint;
- **after** any change of `ROADMAP.md`: the end of `/gh-issues` Step 7, each wave commit of `/dev-pipeline` (its step 3 only, for the ticked items), an archived phase, an edit by hand.

These two skills are global and do not know the page: this rule is what makes them use it. The page owns decisions, order, comments and new ideas; `ROADMAP.md` owns the technical text and what is done. A new idea of the user goes on the page, not in a GitHub issue, unless they ask for an issue.

## ROADMAP conventions

- All items must use `- [ ] X1 · description` format (checkbox + label). Plain `- ` bullets are invisible to dev-pipeline.
- Backlog items have no checkbox (an unchecked box would make the backlog the active milestone): `- BL7 · description`, under the heading of their type (`### Ergonomics`, `### Performance`, `### Analysis and organisation`, `### Windows and installation`, `### Integrations`, `### Quality, tests and docs`). An item moved into a phase gets its box and keeps its label: `- [ ] BL7 · …`. A label is never used twice.
- If an item depends on a later-listed item, note it inline: `(requires: C5)`. dev-pipeline uses this to detect and handle prerequisite inversion — implementing the dependency first and noting the reordering in the commit body.
- Example: `- [ ] C3 · execute_plan — ... (requires: C5)`
- **Gates:** an unchecked item tagged `[gate]` (e.g. `- [ ] AC12 · ◆ Gate G0 — … [gate]`, followed by a `> #### ◆ Gate` checklist block) is a user validation point. dev-pipeline never implements or ticks it; since it stays unchecked, its phase stays the active milestone, so no sprint starts the next phase until the user ticks the gate and fills its `**Outcome:**` line.
- Items cite requirement IDs and the `docs/developer/v2/specs/` page that details them; each phase ends with an acceptance item, then (for some phases) a gate.

## Concurrent sessions

More than one Claude Code session may work in this repo at once (e.g. one session
mid-sprint while another edits the roadmap). This applies to `ROADMAP.md` and
`CLAUDE.md` — files an agent reads once into context and then edits by anchor.

- If an `Edit` result reports the file was modified on disk since it was last read,
  **re-read the file before making any further edit to it** — do not chain more
  anchor-based edits off a stale in-context view.
- Before starting a multi-edit pass on `ROADMAP.md` or `CLAUDE.md` itself, re-read it
  once at the start of the pass rather than trusting an earlier read from the same
  session (see `/dev-pipeline` Step 1's roadmap re-read rule for the canonical example).
- If you route around an instruction from `CLAUDE.md` or one of the global workflow
  agents/skills because it failed in practice (e.g. a documented call form or addressing
  scheme doesn't work), say so explicitly in the run summary and propose the correction —
  a silent workaround leaves a known-bad rule for the next session to hit the same way.

The workflow agents/skills themselves (`~/.claude/agents/`, `~/.claude/skills/`) are
global, not project files — the same re-read-before-multi-edit discipline still applies
if you're editing one of them directly (e.g. during a genericization pass), but the
concurrency risk is lower: they're shared across projects and edited far less often than
`ROADMAP.md`.
