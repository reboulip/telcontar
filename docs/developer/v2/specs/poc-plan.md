# Spec — Phase 0 proofs of concept

Closes the specification's phase 0 ("Décider et prouver"). Each proof answers one question with a
protocol, go / no-go criteria, and a short report page under `docs/developer/v2/poc/` (each new page
gets its `mkdocs.yml` nav entry in the same change). Spike code lived in `spikes/<poc>/` (never
packaged; deleted from `develop` in Phase 38, kept at the tag `g0-spikes`); what survives is promoted into `telcontar/` by later phases.

All proofs that need data use the synthetic corpora (Phase 28 builds them first).

| POC | Question | Depends on | Decision it feeds |
|---|---|---|---|
| POC-1 | Graph engine: LadybugDB vs DuckDB + DuckPGQ vs SQLite tables | corpora (M, L) | ADR-09 / Q-07 |
| POC-2 | MCP Python SDK v2: does it give us what the surface spec needs? | — | ADR-02 |
| POC-3 | Tier-0 local inference: quality, speed, footprint | corpora (S, M) | ADR-14 / Q-31 |
| POC-4 | Embedded runtime on Pydantic AI | POC-2 | ADR-15 |
| POC-5 | View toolchain for shared views | POC-2 | Q-16 |
| POC-6 | Daemon IPC and lifecycle on Windows and Linux | — | ADR-06, ADR-27 |
| POC-7 | Windows packaging and signing | — | ADR-20 / Q-17 |

Reports (2026-11-29): [POC-1](../poc/graph-engine.md) · [POC-2](../poc/mcp-sdk-v2.md) ·
[POC-3](../poc/local-inference.md) · [POC-4](../poc/embedded-runtime.md) ·
[POC-5](../poc/view-toolchain.md) · [POC-6](../poc/daemon-ipc.md) ·
[POC-7](../poc/windows-packaging.md). Summary: the
[Gate G0 brief](../index.md#gate-g0-brief-2026-11-29).

## POC-1 — Graph engine

**Protocol.** Load the projection of `sirh` M and L (documents, fragments, entities, concepts,
KUs, events, relations with properties — synthesised from the ground truth) into: LadybugDB (latest
release, pinned), DuckDB + DuckPGQ, SQLite (node/edge tables, recursive CTEs, igraph for
algorithms). Run the journey query set: 2–3-hop neighbourhood from a concept; shortest paths
person → KU; communities (Louvain) for bundle candidates; PageRank centrality; superseded-chain
walk; full-text entry points; relation validity filtering (`valid_to IS NULL`).

**Measure.** Install (wheels for Windows x64 and Linux x64, Python 3.12–3.13), load and rebuild
time, query p50/p95, disk size, behaviour with one writer + concurrent readers in one process,
version-upgrade path (export/import), code size of each adapter.

**Go for LadybugDB if** wheels install on both OSes; rebuild of M < 2 min; every journey query
p95 < 300 ms on M; algorithms available natively or via a documented path; no blocker in the
single-writer model under the daemon design. **Otherwise** choose the best of DuckPGQ / SQLite on
the same criteria. Record the pinned version and the upgrade procedure.

## POC-2 — MCP SDK v2

**Protocol.** A minimal `MCPServer` with: one tool with output schema and annotations; one
resource with subscription; one prompt with translated title and description; one elicitation
(form) during a tool call; one MCP App resource (`ui://`); a long tool returning a job id; server
instructions. Drive it with the SDK v2 client, an SDK 1.x client, Claude Code and opencode
(manual).

**Go if** all features work with the v2 client; the 1.x client can at least call tools, read
resources and get prompts; Claude Code shows the prompt titles and renders the elicitation form;
startup to first response < 1.5 s (amended at gate G2, 2026-12-08: median < 2 s, worst < 3 s). **Record** what the SDK lacks (Tasks extension, Skills
extension) and the workaround (job tools, file-installed skills).

## POC-3 — Tier-0 local inference

**Protocol.** Run, via ONNX Runtime on CPU: GLiNER2.5-multi (entities: person, organisation, date;
PII), GLiNER2.5-multi-Decide and GLiClass (document type over the profile's types; category over
taxonomy level 1), EmbeddingGemma 300M and Qwen3-Embedding 0.6B (near-duplicate pair pre-sort with
a reranker), on `sirh` (fr), `household` (en), `labo` (de) S and M.

**Measure.** Accuracy / F1 per task and language vs ground truth; calibration (ECE); docs/s on a
2-vCPU runner and on the maintainer's laptop; peak RAM; download size; licence and origin of each
model.

**Go (tier 0 recommended in the setup wizard) if** type classification ≥ 0.8 macro-F1 in each
language, entity F1 ≥ 0.7, throughput ≥ 5 docs/s, peak RAM ≤ 3 GB. Below that, tier 0 stays
available but not recommended for the failing task, and routing defaults that task to `runtime`.
**Record** the chosen model per task with a non-Chinese alternative.

## POC-4 — Embedded runtime (Pydantic AI)

**Protocol.** A Pydantic AI agent connected to the POC-2 server through its MCP client; key from
the OS keyring; one OpenAI-compatible provider (Mammouth or Azure in dev) and one local endpoint
(Ollama, if available); run a two-step skill (status → propose a plan) with elicitation answered by
a callback; stream tokens to stdout.

**Go if** tools, prompts, resources and elicitation work; the `reasoning_effort` retry can be
ported; dependency weight < 60 MB added to the wheel's install; no shell or file tool reachable.
**Else** evaluate fast-agent with the same protocol.

## POC-5 — View toolchain

**Protocol.** Build the plan-review view twice: (a) Vite + Preact (and a quick Svelte variant if
time allows), single-file output; (b) htmx + Alpine.js without a build. Render each in the ext-apps
example host and as a local page served by a tiny HTTP server, with one adapter.

**Decide on** bundle size, developer ergonomics for a tree editor with drag and drop, testability,
CI cost (Node in CI only, no Node at run time), and how a Python-only contributor runs tests.
**Output** the chosen stack and the repository layout for views.

## POC-6 — Daemon IPC

**Protocol.** A toy daemon: JSON-RPC over a named pipe (Windows, `pywin32` or `asyncio` proactor
pipes) and a Unix socket (Linux); on-demand start with a start lock; idle stop; a `KbClient` used by
a CLI and by a stdio MCP relay; two concurrent clients writing through the daemon to SQLite.

**Measure.** Round-trip latency added by the relay (target < 5 ms p95 locally); start time; access
control (another OS user refused — Windows check done by the maintainer); behaviour when the client
is killed mid-job.

**Go if** both OSes pass; **record** the library choice and the protocol envelope.

## POC-7 — Windows packaging and signing

**Protocol.** (1) The maintainer applies to SignPath Foundation (manual; record the date and
outcome). (2) In CI, wrap the existing PyInstaller output into an MSIX with a self-signed test
certificate (MakeAppx / `msix-packaging` tooling); install on a Windows VM without admin; check
that `tct` is on PATH, a per-user registry verb can be added, and uninstall is clean. (3) Check
that the MCPB `binary` server type accepts the PyInstaller executable.

**Go for MSIX-first if** (2) works without admin; **else** plan MSI (WiX) for Phase 38 and keep
the zip. SignPath refusal → Certum fallback (cost noted). *Outcome 2026-11-29: refused for now; builds stay unsigned and signing is in the backlog (ADR-20).* **Output** the package-format decision
(closes the open half of Q-17).

## Exit criterion of Phase 28 (gate G0)

All seven reports exist; [decisions](../decisions.md) records each outcome (ADR status moved from
Conditional to Accepted, or amended); the roadmap items of Phases 29+ are amended if a
decision changed their content.
