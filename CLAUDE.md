# CLAUDE.md — Local Directory Organizer (MCP-based)

## Project Overview

A locally-run, **profile-driven document-intelligence engine**. Given a directory of documents dumped in bulk, it analyzes each one (title, date, type, summary, author, mentioned people, why it's here), records them in a persistent content-addressed memory registry, detects duplicates and modified versions, organizes the tree (rename / move / quarantine), and synthesizes an overall summary — all locally. Everything domain-specific (the document-type vocabulary, entity/role model, extraction guardrails, naming, synthesis template, output sinks) is externalized into a declarative **domain profile**, so the same engine serves different kinds of corpora. Three profiles ship today: **IS/IT-project** (`profiles/is_it_project.toml`, the default), **personal files**, and **research papers** (see `docs/user-guide/profiles.md`). Intelligence comes from an LLM via any OpenAI-compatible endpoint; the server stays deterministic (it persists what the model reasons out).

**Architecture:** MCP-based (Stack B1).
- A custom Python MCP server exposes guarded file-system tools.
- A thin custom Python MCP host runs the agent loop and routes to any OpenAI-compatible endpoint (Azure OpenAI, Mammouth, or another compatible provider).

## Telcontar 2.x refonte (in progress since 2026-11-28)

The description above is **1.x** (v1.3.0). `develop` now carries the 2.x refonte, planned as
ROADMAP Phases 28–38: telcontar becomes a local knowledge-management engine whose main
product is an MCP server (one core library, three facades — MCP server, `tct` CLI, local web
app — and a local daemon that owns the bases). Rules while it runs:

- **Read `docs/developer/v2/` before any 2.x work** — `index.md` (overview, phase map),
  `decisions.md` (ADRs), `architecture.md`, and the detailed `specs/*.md` that each
  ROADMAP item cites. The French functional spec is the Claude Doc
  <https://claude.ai/artifact/X2ypj1YtFTgQt6V4WtNY3q>; requirement IDs (`ARCH-`, `MEC-`,
  `UC-`, `APP-`, `INT-`, `DEP-`, `Q-`) come from it.
- **New code goes in the `telcontar/` package.** `host/`, `server/`, `config/` and the
  1.x tests are frozen (never extended) and are deleted in Phase 31 (the 1.x code pins
  `mcp<2`). 1.x fixes go to the `maint/1.x` branch (from tag `v1.3.0`), released as
  `v1.3.x` tags; 2.x pre-releases (`2.0.0a1`, `2.0.0b1`) go `develop` → `main` as usual.
- **Validation uses synthetic corpora with ground truth only** (`benchmarks/corpusgen/`,
  `docs/developer/v2/specs/testing-validation.md`) — no real user corpus is available.
- **2.x tests isolate user state through `TCT_HOME`** (autouse fixture); the
  `~/.telcontar` leak rule under "Conventions for Claude" applies the same way to the 2.x
  user data/config dirs.
- Sections below that describe tools, outputs, config and structure stay accurate for 1.x
  until Phase 31; Phase 38 rewrites this file's 1.x sections for 2.0.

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

- **Language:** Python (latest stable, 3.12+)
- **Package/env manager:** uv (`uv tool install`, `uv run`)
- **MCP:** MCP Python SDK (server + host)
- **LLM SDK:** openai Python SDK, pointed at an OpenAI-compatible base URL
  - **Prod:** Azure OpenAI GPT-5 (private cloud endpoint)
  - **Dev/test:** GPT-5 via Mammouth API
- **Text extraction:** markitdown, pypdf (and Office formats as needed)
- **OS:** Windows first; keep paths cross-platform (pathlib)

## Architecture

> **For any architecture-level, effort-estimate, or "how does X work" question, read
> `docs/developer/architecture/` and `docs/developer/modules/` first** — they are the
> maintained, current source of truth (kept up to date by the `doc-keeper` subagent) for
> component boundaries, data flow, and per-file responsibilities. Each is split into a
> `core.md` (config/server/non-web host) and a `web-ui.md` (`host/web/`) page; read
> whichever matches the area in question, or both for a full picture. Prefer those reads
> over Glob/Grep-exploring `host/`/`server/` from scratch.

### Components

1. **MCP Server** (`server/`) — exposes file tools, owns all guardrails, the quarantine logic, and the undo journal. Never deletes.
2. **MCP Host** (`host/`) — runs the agent loop, connects to the MCP server over stdio, manages the plan/approval flow and config.
3. **Config** (`config/`) — env-based, swaps dev/prod endpoints.

### Data flow

```
User → Host (agent loop) → MCP Server (tools) → Local filesystem
              ↑                      ↓
       OpenAI-compatible       Undo journal +
       endpoint (LLM)          quarantine folder
```

## Configuration

Single env-based config. Swap dev ↔ prod by changing base URL + key only.

```env
# --- LLM endpoint ---
LLM_BASE_URL=        # Azure (prod) or Mammouth (dev) base URL
LLM_API_KEY=
LLM_MODEL=gpt-5
LLM_API_VERSION=     # Azure only; ignored for Mammouth

# --- Safety ---
APPROVAL_MODE=always # always | destructive_only | never
QUARANTINE_DIR=_quarantine
JOURNAL_PATH=.organizer/journal.jsonl

# --- Domain profile ---
PROFILE=is_it_project        # which profiles/<name>.toml to load
PROFILES_DIR=profiles
REGISTRY_PATH=.organizer/registry.json

# --- Egress / extraction ---
MAX_SNIPPET_CHARS=4000   # defense-in-depth even though full content is allowed
ALLOWLIST_DIRS=          # optional: restrict content upload to these dirs
```

> **Note:** Azure OpenAI and Mammouth are both OpenAI-compatible. Use the openai SDK with `base_url`/`api_key` overrides. For Azure, set `api_version` and the deployment-style endpoint; for Mammouth, the standard base URL. **No code change to switch — config only.**

## Domain Profiles

Everything domain-specific lives in a declarative TOML profile under `profiles/`. A profile defines the document-type vocabulary, the entity/role taxonomy and salient-actor cap, the extraction fields (required vs optional "IF POSSIBLE" guardrails), the naming convention, the synthesis template, and the output sinks. The active profile is chosen by the `profile` setting (default `is_it_project`); the host composes its system prompt from it and `record_document` validates against it. Three profiles ship today — `is_it_project.toml` (default), `personal_files.toml`, `research_papers.toml` — see `docs/user-guide/profiles.md`. Add a sibling `.toml` to adapt telcontar to a different corpus — no code change.

## Safety Model

### Approval modes (`APPROVAL_MODE`)

| Mode | Description |
|---|---|
| `always` (default, start here) | Every plan, destructive or not, requires explicit user approval before execution. |
| `destructive_only` | Only moves/renames/quarantine need approval; read-only ops (index, summary) run freely. |
| `never` | Full autonomy (only after trust is established). |

Start at `always`; relax over time via config — no code changes.

### Plan → Approve → Execute flow

1. Agent inspects the tree (read-only tools).
2. Agent emits a structured plan (list of proposed ops).
3. Plan is shown to the user (human-readable diff).
4. On approval, Host calls `execute_plan`.
5. Every executed op is appended to the undo journal.

### Non-negotiable rules

- **Never delete.** Clutter goes to `QUARANTINE_DIR`.
- **Never overwrite.** On name collision, suffix or skip — never clobber.
- **Every destructive op is journaled and reversible** via `undo_last`.

## MCP Tools (Server)

**Read-only** (safe, may run without approval depending on mode):
- `list_dir(path)` — enumerate entries with metadata (size, type, mtime).
- `read_file(path, max_chars)` — content up to `MAX_SNIPPET_CHARS`.
- `extract_text(path, max_chars)` — text from PDF/Office via markitdown/pypdf.

**Plan-building** (write to plan, do not execute):
- `propose_rename(path, new_name)`
- `propose_move(path, dest_dir)`
- `propose_quarantine(path)`

**Document memory (registry):**
- `compute_checksum(path)` — sha256 of a file, its unique content id.
- `record_document(checksum, path, title, type, summary, provenance, date, entities)` — upsert an analyzed document into the registry; `type` is validated against the active profile, `entities` is a list of `{name, role, kind}` (author = an entity with role "author", only when explicit).
- `get_registry()` / `list_documents()` / `get_document(checksum)` — read-only views of the registry.
- `find_duplicates()` — fuzzy candidate-duplicate clusters (title-token similarity within a type) for the host to judge.
- `find_modified_documents()` — documents sharing a title but differing in content (modified versions).

**Gated execution** (respect `APPROVAL_MODE`):
- `execute_plan(plan_id)` — apply approved ops; journal each one.
- `write_index(path)` — emit Markdown index + JSON manifest.
- `write_summary(path)` — emit overall summary.

**Recovery:**
- `undo_last()` — revert the most recent journaled op.

**No delete tool exists. Quarantine only.**

> **Two journals:** the **undo journal** (`.organizer/journal.jsonl`, file operations, drives `undo_last`) is distinct from the future project **event journal**. `execute_plan` reconciles registry paths automatically as files move (the checksum stays the identity).

## Outputs

- `INDEX.md` — human-readable index of the organized tree.
- `manifest.json` — structured file metadata + final locations.
- `SUMMARY.md` — overall summary of the directory's contents.
- `.organizer/journal.jsonl` — append-only undo journal.

## Project Structure

```
project/
├── CLAUDE.md
├── ROADMAP.md
├── pyproject.toml          # uv-managed
├── .env                    # config (gitignored)
├── host/                   # MCP host: agent.py (agent loop), web/ (web UI),
│                           # main.py (thin CLI entry point)
├── server/                 # MCP server: tools.py (tool implementations) + guards.py,
│                           # journal.py, extract.py, profile.py, registry.py, archive.py,
│                           # events.py, graph.py, sinks.py, egress.py, plan.py, main.py
├── config/
│   └── settings.py         # env loading + validation
├── profiles/
│   ├── is_it_project.toml  # default domain profile
│   ├── personal_files.toml
│   └── research_papers.toml
├── docs/developer/         # architecture/, modules/ — maintained source of truth
└── tests/
```

> **Note:** this tree is a rough map, not authoritative — it has drifted before (e.g. it once
> omitted `host/web/` entirely). `docs/developer/architecture/` and
> `docs/developer/modules/` are the maintained, current source of truth; see the pointer
> under "## Architecture" above.

## Documentation Ownership

Which doc owns which topic — the `doc-keeper` agent (and anyone editing docs by hand) uses this to route a change to the right page instead of guessing or duplicating content.

| File | Scope |
|------|-------|
| `README.md` | User-facing: setup, prerequisites, usage, config env vars, high-level feature list. |
| `docs/developer/architecture/core.md` | Components, responsibilities, data flow — everything except the web UI. |
| `docs/developer/architecture/web-ui.md` | The NiceGUI web UI's own architecture and design decisions (`host/web/`). |
| `docs/reference/mcp-tools.md` | Per-tool reference: signature, description, inputs, outputs, safety category. One entry per MCP tool. |
| `docs/developer/internals/plan-lifecycle.md` | Design doc for the plan + journal system (states, transitions, reconciliation). |
| `docs/developer/modules/core.md` | Per-module reference for `config/`, `server/`, and `host/`'s non-web modules (key types/functions, design notes). No `(~NNN lines)` annotations — these go stale and are never maintained; strip them on sight rather than correcting the number. |
| `docs/developer/modules/web-ui.md` | Per-module reference for `host/web/*.py`. Same no-line-count-annotation rule. |
| `docs/developer/security-model.md` | Living security audit: trust boundaries, egress/capability surface, threat model, findings register (§5), remediation plan (§6). When a change closes or partially closes a finding, mark the affected remediation item `**[Status — YYYY-MM-DD, see Px #N]**` (Status: Done / Mitigated / Remediated / Partially remediated), strike through the closed portion with `~~...~~` and replace it with what actually changed, then apply the same marker to the corresponding §5 row. Touch only the specific finding/remediation item a change affects — never rewrite unrelated rows, never rewrite history. |
| `docs/user-guide/*.md`, `docs/getting-started/*.md`, `docs/index.md` | User-facing guides (approval modes, how-it-works, outputs, quickstart, configuration) and the docs home page. |
| New `docs/**/*.md` pages | Create one only when a change introduces a substantial subsystem with no home above. **Every new page needs a `nav:` entry in `mkdocs.yml` in the same edit that creates it** — `mkdocs build --strict` (the CI docs gate) fails on any page present on disk but missing from `nav:`. |

Match the existing format of whatever page you're editing (the tools reference uses a fixed per-tool template; architecture uses bold component headers and an ASCII data-flow block) — mirror heading levels, tone, and code-fence style rather than reformatting. Document only what is true in the code as it stands, not intended or planned behaviour.

## Development Setup

```bash
# Install Python + dev + test deps via uv (one call — see docs/developer/contributing.md
# for why separate `uv sync --group X` calls fight each other instead of adding up)
uv sync --group dev --group test

# Activate the pre-commit hook (one-time per clone)
uv run pre-commit install

# Run the MCP server (stdio) — usually launched by the host
uv run python -m server.main

# Run the host (agent loop) against a target directory
uv run python -m host.main --target "C:\path\to\messy\dir"

# Run the test suite
uv run --group test pytest -q --tb=short
```

For dev, point `LLM_BASE_URL`/`LLM_API_KEY` at Mammouth. For prod, point them at the Azure OpenAI private endpoint. Nothing else changes.

**Git remote access — use HTTPS, not SSH:** `origin` is configured as an SSH remote (`git@github.com:...`), but in this container `~/.ssh` is root-owned and unwritable by the `dev` user, so `known_hosts` can never be populated and any SSH `git pull`/`push`/`fetch` fails with "Host key verification failed" — this is not transient, don't waste a round-trip rediscovering it. Use the HTTPS form instead: `git -c url."https://github.com/".insteadOf="git@github.com:" pull/push/fetch`, or just run the one-off command against `https://github.com/<org>/<repo>.git` directly. HTTPS auth goes through `gh`: `gh auth setup-git` registered `gh auth git-credential` as git's credential helper for github.com (global git config, 2026-11-28). If a push fails with "could not read Username", check `gh auth status` — an invalid token needs `gh auth login` (the user runs it: `! gh auth login`), then re-run `gh auth setup-git` if the helper is missing.

**Toolchain:** ruff (lint + format), mypy (type check, CI gate: `uv run mypy host server config telcontar`), ty (fast local type check: `uv run ty check host server config telcontar`), pytest (tests). All four run in `.pre-commit-config.yaml`; pytest is the exception kept out of the git hook (too slow per-commit) — it's gated instead by `/test-select` before each commit and by CI on every PR. Full reference: `docs/developer/contributing.md`.

**Full test suite runtime:** ~165-180s for 1388 tests, slow ones deselected (measured 2026-11-29 — grows as the roadmap adds tests; re-measure occasionally). `/test-select` uses this figure to decide whether to just run the full suite instead of computing a scoped subset — see that skill for the current threshold logic.

## Conventions for Claude / the Agent

- Always run in `APPROVAL_MODE=always` during development.
- Propose before you execute. Build the full plan, then await approval.
- Never invent a delete capability. Quarantine is the only removal path.
- Respect `MAX_SNIPPET_CHARS` and `ALLOWLIST_DIRS` for content egress.
- Use pathlib everywhere; keep Windows path handling correct.
- Journal every destructive op so `undo_last` always works.
- Prefer idempotent operations; re-running a plan must not double-apply.
- Any change that reads or writes a path derived from `config.settings._USER_CONFIG_DIR`, or introduces a new `Path.home()`/`os.path.expanduser`-derived path that touches `~/.telcontar/`, must be manually verified not to leak into the real `~/.telcontar/` during a test run (e.g. `ls -la ~/.telcontar/` before/after `pytest`) as part of that change's own test pass. The global `_isolated_user_config_dir` autouse fixture in `tests/conftest.py` only patches `_USER_CONFIG_DIR` — a hardcoded `Path.home()` call that bypasses it (writing/reading `~/.telcontar` directly instead of going through `_USER_CONFIG_DIR`) would leak silently; this class of bug has already happened once, via AgentBridge/QueryBridge session checkpointing before the fixture existed.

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

1. Bump `version` in `pyproject.toml` (PEP 440 — e.g. `1.0.0`, or `0.1.0b2` for a beta), commit.
   Commit message: `chore: bump version to X.Y.Z (beta)` — drop " (beta)" for a stable release.
2. Push the branch, then push an annotated tag `vX.Y.Z[abrc]N` (e.g. `v0.1.0b2`).

CI then runs `uv build` and creates a GitHub Release with the wheel + sdist attached and auto-generated notes — marked **prerelease** when the tag contains `a`, `b`, or `rc`. It also publishes to PyPI when the `PYPI_ENABLED` repo variable is `true` (otherwise that job is skipped).

- The same tag also triggers `.github/workflows/windows-build.yml`, which builds a PyInstaller Windows zip (`telcontar-X.Y.Z-windows-x64.zip` + `.sha256`, with a provenance attestation) and attaches it to the release. A failed Windows build does not block the wheel/sdist/PyPI release — check that the zip is attached when verifying the release.
- **Do NOT** manually `uv build` + `gh release create` — CI does it, and a manual `gh release create` conflicts with the auto-created release ("release with the same tag name already exists").
- To improve the auto-generated notes, run `gh release edit <tag> --notes-file <file>` after the workflow has published.

## Issue Tracking

ROADMAP items that resolve a GitHub issue must tag it inline: `[#N]` at the end of the line (see Phases 10–11 for examples). On every push to `main` (i.e. after a develop→main PR or hotfix merges), `.github/workflows/close-resolved-issues.yml` scans ROADMAP.md for `[x]` items carrying an `[#N]` tag and auto-closes the matching issue if still open, with a comment citing the roadmap line and commit SHA. No manual issue-closing should be needed once this convention is followed.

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

## ROADMAP conventions

- All items must use `- [ ] X1 · description` format (checkbox + label). Plain `- ` bullets are invisible to dev-pipeline.
- If an item depends on a later-listed item, note it inline: `(requires: C5)`. dev-pipeline uses this to detect and handle prerequisite inversion — implementing the dependency first and noting the reordering in the commit body.
- Example: `- [ ] C3 · execute_plan — ... (requires: C5)`
- **Gates:** an unchecked item tagged `[gate]` (e.g. `- [ ] AC12 · ◆ Gate G0 — … [gate]`, followed by a `> #### ◆ Gate` checklist block) is a user validation point. dev-pipeline never implements or ticks it; since it stays unchecked, its phase stays the active milestone, so no sprint starts the next phase until the user ticks the gate and fills its `**Outcome:**` line.
- 2.x items (Phases 28–38) cite requirement IDs and the `docs/developer/v2/specs/` page that details them; each phase ends with an acceptance item, then (for some phases) a gate.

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

## Roadmap / Future

> These are 1.x-era notes, now superseded by the 2.x plan (ROADMAP Phases 28–38):
> `destructive_only` conformance → Phase 32 (AG3); semantic search → after-2.0 backlog;
> reusable MCP server for other hosts → the whole 2.x refonte; memory editor → `memory.md`
> as a resource plus the app; batch extraction → daemon jobs. Kept for history; do not
> schedule them on `develop` as 1.x work.

- Relax `APPROVAL_MODE` to `destructive_only` once trusted.
- Persistent embedding index for semantic search (optional Stack C add-on).
- Reusable MCP server consumable by other MCP hosts (e.g., Claude Desktop).
- Batch/parallel extraction for large trees.
- Fix `destructive_only`'s behavior to match its documentation: `CLAUDE.md`/the
  user guide say it lets read-only ops (`index`, `summary`) run without approval,
  but `execute_plan` currently gates on every mode except `never`, and
  `write_index`/`write_summary` are ungated in every mode. Found during Phase 25
  planning; deliberately left unfixed there to keep that sprint's scope to Z5.
- Web-UI editor for `.organizer/memory.md` (Phase 25 Z5 shipped agent-write +
  file-read only; hand-editing the file currently requires an external text
  editor).
- Consecutive-analysis-failure circuit breaker: today a bad LLM config (wrong
  model, etc.) burns through an entire corpus's analysis batches — each failing
  once, retrying once, then getting skipped — before Z2's mid-session reload
  (Phase 25) gets a chance to help. Abort analysis after some number of
  consecutive failed batches with an actionable error, and/or re-queue batches
  skipped before a successful reload.
