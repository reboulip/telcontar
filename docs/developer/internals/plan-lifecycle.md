# Plan Lifecycle (Phase 3)

!!! warning "Telcontar 1.x"
    This page describes telcontar 1.x. Its code was removed from `develop` in Phase 31 and lives on the [maint/1.x](https://github.com/reboulip/telcontar/tree/maint/1.x) branch. The 2.x documentation comes with 2.0 (Phase 38).

Design document for the plan + journal system that enables stateful, reversible operations across multiple concurrent sessions.

## Plan States

A plan moves through these states:

```
pending → approved → executing → done
        ↘ rejected
```

Or on failure:

```
executing → stopped (if >3 ops fail in a single run)
         → failed   (if execute_plan is called on a plan already in error state)
```

### State Descriptions

**pending**
Initial state after propose_* calls. The plan contains a list of proposed operations but has not been approved by the user. Multiple proposals may accumulate in a single pending plan via repeated propose_* calls with the same plan_id.

A pending plan only ever reaches the user when the agent calls execute_plan — that call is what triggers the host's approval UI, not something that happens after approval. If the agent's turn ends with a plan still pending and execute_plan was never called this run (the T1 bug: the plan was fully staged/reviewed but the turn ended anyway), the host's agent loop (`host/agent.py::run_agent_loop`) detects this by live-checking the plan's state and re-prompts the agent once to call execute_plan, rather than leaving the plan invisible to the user. This is a host-side reliability guard, not a plan-engine state transition — the plan itself stays in pending exactly as before.

**approved**
User has reviewed the plan and explicitly approved it. Only plans in approved state may be executed. Approval is recorded but not persisted in this design—the host manages it in memory.

**executing**
execute_plan is running. Operations are applied one by one. If an operation fails, the system retries — 3 attempts total — before marking it failed. Each successful operation is journaled immediately. If more than 3 operations fail in a single execution run, the plan transitions to stopped and a hard_stop journal entry is written.

**done**
All operations in the plan executed successfully. The plan persists on disk but is no longer acted upon.

**stopped**
Execution encountered more than 3 failures in a single run. A detailed hard_stop journal entry documents the failure context. Requires manual intervention or undo_last to recover.

**failed**
Reserved for future use: if execute_plan is called on a plan that is already in a terminal state.

## Persistence

Plans and journal entries are stored as flat files on disk. They persist across crashes and restarts, allowing for safe long-running or resumed operations.

### Plan Files

Location: .organizer/plans/<plan_id>.json

Example plan file:

```json
{
  "plan_id": "uuid-12345-abcde",
  "created_at": "2026-06-21T14:23:45.123Z",
  "state": "pending",
  "operations": [
    {
      "op_id": 0,
      "op_type": "rename",
      "src": "C:\\Users\\user\\folder\\old_name.txt",
      "new_name": "new_name.txt",
      "proposed_at": "2026-06-21T14:23:45.123Z",
      "status": "pending"
    },
    {
      "op_id": 1,
      "op_type": "move",
      "src": "C:\\Users\\user\\folder\\file.docx",
      "dest_dir": "C:\\Users\\user\\folder\\Documents",
      "proposed_at": "2026-06-21T14:24:10.456Z",
      "status": "pending"
    },
    {
      "op_id": 2,
      "op_type": "quarantine",
      "src": "C:\\Users\\user\\folder\\junk.tmp",
      "proposed_at": "2026-06-21T14:24:15.789Z",
      "status": "pending"
    }
  ]
}
```

Fields:
- plan_id: Stable UUID identifying the plan. Multiple plans may be active concurrently.
- created_at: ISO 8601 timestamp when the plan was first created.
- state: Current state of the plan (pending, approved, executing, done, stopped, failed).
- rationale: Plain-language explanation of the plan's philosophy, set via `set_plan_rationale(plan_id, rationale)`. Empty string (`""`) by default and when not yet set. Displayed above the op list in the host's approval modal (not shown in the example below, which predates this field).
- folder_notes: Agent-supplied per-folder purpose notes, set via `set_plan_folder_notes(plan_id, notes)`. Maps a target folder path to a short one-line purpose note (e.g. `{"01_decisions": "Formal decision records"}`); blank keys/notes are dropped and non-string values coerced to str. Empty dict (`{}`) by default and when not yet set. Rendered beside each folder in the host's target-layout tree preview, shown between the rationale and the op list when the plan has any `move`/`quarantine` destinations (not shown in the example below, which predates this field).
- operations: List of proposed operations.
  - op_id: Sequential index within the plan (0, 1, 2, ...).
  - op_type: rename, move, quarantine, create_file, update_file, create_dir, archive_document, compress_quarantine, or memory_note (Z5).
  - src: Absolute path to the source file or directory. For memory_note, the persistent memory file's own path (`MEMORY_PATH`) — several memory_note ops legitimately share this same `src` within one plan.
  - new_name (rename only): New name for the file (not a path).
  - dest_dir (move only): Absolute path to the destination directory.
  - params: Op-specific data that doesn't fit src/dst — e.g. `{"content": ...}` for create_file/update_file, `{"content": ..., "overwrite": ...}` for update_file, `{"reason": ...}` for quarantine (V10 — a user-facing justification such as "duplicate of X"; empty string if the agent supplied none), `{"checksum": ..., "reason": ...}` for archive_document, `{"delete_originals": ...}` for compress_quarantine, `{"note": ...}` for memory_note (Z5 — the note text, ≤500 chars). `null` for op types that carry no extra data (rename, move, create_dir).
  - proposed_at: ISO 8601 timestamp when the operation was proposed.
  - status: Current status of the operation within the plan. May be pending, completed, or failed.

**All mutating tools are staged this way.** As of the M1 security-hardening pass, there is no tool that touches the filesystem directly — `propose_create_file`, `propose_update_file`, `propose_create_dir`, `propose_archive_document`, and `propose_compress_quarantine` stage ops onto a plan exactly like `propose_rename`/`propose_move`/`propose_quarantine`, and only `execute_plan` applies them. `archive_document` and `compress_quarantine` ops reuse the pre-existing standalone functions of the same name at execution time rather than duplicating their logic; both self-journal under their own `op_type` (`quarantine` and `compress` respectively) instead of the generic entry `execute_plan` writes for other op types. As of Z5, `propose_memory_note` stages a `memory_note` op the same way — the sole write path into the persistent per-directory memory file (`MEMORY_PATH`, default `.organizer/memory.md`); at execution it too reuses a standalone function (`append_memory_note`), self-journaling under its own `op_type`, `memory_note` (unlike `archive_document`/`compress_quarantine`, it is not renamed on write).

### Journal (JSONL)

Location: .organizer/journal.jsonl (or value of JOURNAL_PATH)

Format: One JSON object per line (JSONL). Each entry represents a single executed operation or a system event (hard stop).

Example journal entries:

```jsonl
{"timestamp": "2026-06-21T14:25:00.111Z", "plan_id": "uuid-12345-abcde", "op_id": 0, "op_type": "rename", "src": "C:\\Users\\user\\folder\\old_name.txt", "new_name": "new_name.txt", "status": "done"}
{"timestamp": "2026-06-21T14:25:01.222Z", "plan_id": "uuid-12345-abcde", "op_id": 1, "op_type": "move", "src": "C:\\Users\\user\\folder\\file.docx", "dest_dir": "C:\\Users\\user\\folder\\Documents", "final_path": "C:\\Users\\user\\folder\\Documents\\file.docx", "status": "done"}
{"timestamp": "2026-06-21T14:25:05.333Z", "plan_id": "uuid-12345-abcde", "op_id": 2, "op_type": "quarantine", "src": "C:\\Users\\user\\folder\\junk.tmp", "quarantine_path": "C:\\Users\\user\\folder\\_quarantine\\junk.tmp", "status": "done"}
```

Fields in normal operation entries:
- timestamp: ISO 8601 timestamp when the operation was executed.
- plan_id: References the plan this operation belongs to (not present for compress or memory_note entries).
- op_id: Index within the plan (not present for compress or memory_note entries).
- op_type: rename, move, quarantine, compress, or memory_note (Z5).
- src: Source path (rename, move, quarantine, memory_note — the memory file's own path).
- new_name (rename only): New name.
- dest_dir (move only): Destination directory.
- final_path (move only): Absolute path to the file after the move.
- quarantine_path (quarantine only): Absolute path to the file in quarantine.
- archive (compress only): Absolute path of the created zip archive.
- quarantine_dir (compress only): Absolute path of the quarantine directory that was compressed.
- files (compress only): List of `{name, src, sha256, size}` dicts — one per bundled file.
- deleted_originals (compress only): Boolean — whether the source files were deleted after verification.
- note, offset, bytes (memory_note only, Z5): the appended note text, the file's byte size before the append (`offset`), and the number of bytes written (`bytes`) — together these let `undo_last` truncate the file back to exactly `offset`, verifying first that the file's current size still equals `offset + bytes` (refusing, rather than corrupting the file, if a later note or a hand-edit changed it since).
- status: Always done for successful journal entries (not present for compress or memory_note entries).
- target_kind, reason (Y6, empty-folder sweep entries only): a folder the sweep disposed of is journaled under the same `quarantine`/`rename` `op_type` as a normal file operation, plus these two extra fields: `target_kind: "dir"` and `reason: "emptied_by_plan"`. `undo_last` does not inspect either field — it reverses `quarantine`/`rename` entries the same way regardless of whether they target a file or a sweep-disposed folder, so no new undo code path was needed.

Fields in hard_stop entries:
- timestamp: When the hard stop was triggered.
- plan_id: References the plan that encountered the failure.
- op_type: Literally "hard_stop".
- failed_count: Total operations that failed in this run.
- stopped_at_op_id: Index of the operation that triggered the hard stop.
- error_summary: Brief human-readable summary.
- details: Array of failed operations with their errors.

## Proposing Operations

Proposal tools append operations to a plan without executing them.

### propose_rename(path: str, new_name: str) -> dict

Propose renaming a file.

**Inputs:**
- path: Absolute path to the file.
- new_name: New name (not a path; e.g., "clean_filename.txt").

**Processing:**
1. Validate that path is a file that exists.
2. Check for collision: if a file named new_name already exists in the same directory, raise FileExistsError. This eager guard prevents invalid plans.
3. Create or load the plan file for the given plan_id (from context or environment).
4. Append a new operation object to the operations list.
5. Write the plan file back to disk.

**Output:**
```json
{
  "plan_id": "uuid-12345-abcde",
  "op_id": 2,
  "op_type": "rename",
  "src": "C:\\Users\\user\\folder\\old_name.txt",
  "new_name": "new_name.txt",
  "status": "pending"
}
```

### propose_move(path: str, dest_dir: str) -> dict

Propose moving a file to a different directory.

**Inputs:**
- path: Absolute path to the file.
- dest_dir: Absolute path to the destination directory.

**Processing:**
1. Validate that path is a file and dest_dir is either an existing directory or the exact path of a `create_dir` op already queued earlier in the same pending plan (so a create-then-move sequence can be proposed within one plan); otherwise raise ValueError.
2. Check for collision: if a file with the same name already exists in dest_dir, raise FileExistsError.
3. Append the operation to the plan.
4. Write the plan file.

### propose_quarantine_dir(path: str, reason: str = "") -> dict

(AA1) Propose moving a whole old folder to the quarantine directory, only when replacing an existing folder structure. Stages a `quarantine` op with `params {reason, target_kind: "dir"}`. Refused at proposal time for a protected folder (target root, outside the target, `.organizer`, quarantine dir), a folder already staged, a folder the plan creates or moves documents into, and a folder still holding non-residue documents that the plan does not move out, quarantine or archive. See `execute_plan` below for the execution-time ordering and re-check.

### propose_quarantine(path: str, reason: str = "") -> dict

Propose moving a file to the quarantine directory.

**Inputs:**
- path: Absolute path to the file.
- reason (V10): Short, concrete justification for quarantining the file — duplicate of X, superseded by Y, unreadable *and* superfluous, etc. Not validated or required by the server (an empty string is accepted), but the host's ORGANIZE system prompt instructs the agent to always supply one and no longer accepts "unreadable" alone as sufficient; a blank reason displays to the user as "no reason given" at approval time.

**Processing:**
1. Validate that path is a file.
2. Generate a safe destination path in QUARANTINE_DIR using safe_quarantine_path (handles collisions by suffixing).
3. Append the operation to the plan, storing `reason` (stripped of surrounding whitespace) in `params.reason`.
4. Write the plan file.

### propose_create_file(path, content, plan_id) -> dict / propose_update_file(path, content, plan_id, overwrite=False) -> dict / propose_create_dir(path, plan_id) -> dict / propose_archive_document(checksum, plan_id, reason="") -> dict / propose_compress_quarantine(plan_id, delete_originals=True) -> dict

Added by the M1 security-hardening pass, these stage the create_file, update_file, create_dir, archive_document, and compress_quarantine op types the same way: an eager check at proposal time (collision check for create_file/create_dir; existence check for update_file unless `overwrite=True`; registry lookup for archive_document), then append the op — with any op-specific data in `params` (see the op schema above) — to the plan and write it back to disk. None of the five touches the filesystem at proposal time; all five only take effect when the plan is approved and executed.

### propose_memory_note(note: str, plan_id: str, plans_dir, memory_path, max_chars) -> dict

Added by Z5. Stage a `memory_note` op — the only write path into the persistent per-directory memory file. `memory_path`/`max_chars` are server-resolved from config (`MEMORY_PATH`/`MAX_SNIPPET_CHARS`), never agent-supplied.

**Processing:**
1. Validate `note`: raise `ValueError` if blank, or longer than 500 chars (`_MAX_MEMORY_NOTE_CHARS`).
2. Load the pending plan for `plan_id`.
3. If the plan already has 10 memory_note ops staged (`_MAX_MEMORY_NOTES_PER_PLAN`), skip: return `{"skipped": True, "reason": ...}`, no op added.
4. If an equivalent note (case/whitespace-insensitive, via `contains_note`) is already staged in this plan, skip the same way.
5. If an equivalent note is already recorded in the memory file itself, skip the same way.
6. If the memory file's current content is already at `max_chars` (the same cap `read_memory` head-truncates at for prompt injection — writing further would never actually be seen by a future run), skip the same way.
7. Otherwise append a `memory_note` op (`src` = `memory_path`, `dst` = `""`, `params.note` = the stripped note text) to the plan and write it back to disk.

None of the skip conditions is an error — they're expected outcomes the agent doesn't need to react to, distinct from the `ValueError`s in step 1.

## Reviewing a Plan

### review_plan(plan_id: str) -> dict

Scan a plan for issues without modifying it.

**Processing:**
1. Load the plan file for plan_id.
2. Scan all operations for duplicate (src, op_type) pairs. Flag these as conflicts. `memory_note` ops (Z5) are skipped entirely by this scan — several notes legitimately share one `src` (the memory file's own path) within a single plan, which is not a duplicate-op mistake.
3. Validate that all source files still exist, except for `create_dir` ops — their `src` holds the not-yet-created destination directory, not an existing path — and `memory_note` ops (Z5) — their `src`, the memory file, legitimately doesn't exist yet on the first-ever note — both skipped by this check.
4. Return a report.

## Executing a Plan

### execute_plan(plan_id, plans_dir, journal_path, registry_path=None, quarantine_dir=None, archive_path=None, target_dir=None, empty_folder_policy="quarantine", memory_path=None) -> dict

Apply all operations in an approved plan. Must be in approved state. `quarantine_dir` and `archive_path` are only required if the plan contains an `archive_document` or `compress_quarantine` op; `memory_path` (Z5) is only required if the plan contains a `memory_note` op; the MCP-exposed tool signature is just `execute_plan(plan_id: str) -> dict` — the server fills in the rest from config. `target_dir` and `empty_folder_policy` (Y6, GH #57) are likewise config-sourced (`cfg.target_dir`/`cfg.empty_folder_policy`), not model-supplied.

**Processing:**
1. Load the plan file.
2. Check state is approved; raise if not.
3. Transition plan state to executing and write to disk.
4. Execute operations in three sub-phases, not strict plan order: all `create_dir` ops run first (each group keeping its original relative order), then every other op type, also in its original relative order, then (AA1) whole-folder quarantine ops (`quarantine` ops with `params.target_kind == "dir"`, from `propose_quarantine_dir`) last, sorted deepest-first by path depth. This guarantees a `create_dir` an op like `move` depends on has already run, regardless of how the two were interleaved when authored, and that every document staged to leave an old folder has moved before the folder itself does. Before a folder quarantine runs, `_check_dir_quarantine_at_execution` re-checks the disk (protected-path rules; only residue such as `INDEX.md`, dotfiles or empty subfolders left); if documents remain (for example a move was unticked at approval) the op fails non-retryably with an error naming them and the folder stays in place. Their journal entries carry `target_kind: "dir"` and `reason`, and registry reconciliation is skipped for them. The persisted `Plan.ops` order and the approval-view display order are untouched — only the in-memory iteration order for this run is reshuffled. For each operation in that iteration order:
   a. Resolve the op's source: if an earlier op in this same run already relocated the file (see below), use its current path; otherwise use the op's original `src`.
   b. Attempt to execute it against the resolved source: `rename`/`move`/`quarantine`/`create_file`/`update_file`/`create_dir` are applied directly; `archive_document`/`compress_quarantine`/`memory_note` (Z5) are delegated to the pre-existing standalone functions of the same name (they self-journal and are skipped by step c's generic journal append) — the `memory_note` branch raises `ValueError` if `memory_path` was not supplied. `move`, like `quarantine`, creates its destination directory (`mkdir(parents=True, exist_ok=True)`) before checking for collision — a second line of defense if the op's own `create_dir` was deselected, failed, or never proposed, so a move targeting a missing destination self-heals instead of hard-stopping.
   c. On success: update operation status to completed, append a journal entry for non-self-journaling op types (recording the resolved source, not necessarily the original `src`), record the file's new location for later ops, update plan file.
   d. On failure: retry — 3 attempts total. After the 3rd failed attempt, mark operation status as failed and continue.
5. After all operations:
   a. If failed count > 3, transition plan state to stopped, append a hard_stop journal entry, and return immediately — the empty-folder sweep below does not run.
   b. Otherwise, sweep for empty folders (Y6, see below), then transition plan state to done and write to disk.
6. Return a summary, including `emptied_folders` (the sweep's results, `[]` on the hard-stop path or when the sweep did not run).

**Empty-folder sweep (Y6, GH #57)**

When `target_dir` is set (every host call site sets it via `server/main.py`'s wrapper), `execute_plan` disposes of any directory its own `move`/`quarantine`/`archive_document` ops left empty — never `rename`, and never a directory this same run created via `create_dir`. "Empty" is strictly zero entries.

1. While applying ops (step 4 above), the parent directory of every completed `move`/`quarantine`/`archive_document` op's *original* location is recorded as a candidate, and every completed `create_dir`'s destination is recorded as plan-created (protected from disposal even if later found empty).
2. After the op loop, each candidate is processed deepest-first: skipped if it no longer exists, is protected (`server/guards.py::is_sweep_protected` — the target root itself, anything outside it, `QUARANTINE_DIR` or an ancestor/descendant of it, `.organizer`, or a plan-created dir), or is not actually empty.
3. An eligible folder is disposed of per `empty_folder_policy`: `"quarantine"` (default) moves it into `QUARANTINE_DIR` (`server/guards.py::safe_quarantine_dir_path`, whole-basename-suffixed on collision), falling back to an in-place `_empty_`-prefixed rename (`empty_marker_path`) on any `OSError`; `"rename"` always does the in-place rename; `"off"` skips the sweep entirely.
4. Disposing of a folder re-queues its parent, so a multi-level hollow shell (e.g. both `a/b` and `a` left empty) collapses via two separate journaled entries, not one.
5. Each disposal is journaled immediately, reusing the existing `quarantine`/`rename` `op_type` (see Journal fields below) — so `undo_last` reverses it with the same code path it already has for those op types, no new handling needed. A failed disposal (`OSError`) is recorded in the returned `emptied_folders` list with `"action": "skipped"` and an `error` message, but never aborts the sweep or fails the plan.

This is treated as a fully journaled, automatic consequence of the already-approved moves, not a new operation requiring its own separate approval — an explicit decision made during sprint planning, not an implementation default (see [Security Model](../security-model.md)).

**Chained operations within a single run**

Ops are staged against the file's original path (`src` at propose time). Within one `execute_plan` run, an earlier op may relocate a file before a later op that was staged against that same original path runs — the canonical case is a `rename` followed by a `move` on the same file. `execute_plan` tracks each file's current on-disk location in an in-memory map, keyed by the op's original `src`, and resolves that map before applying every op. So a rename A → B followed by a move (both staged against original path A) moves the *renamed* file B into the destination, landing at `dest/B` — not a stale reference to A. Each journal entry records the resolved (effective) source path actually used for that op, so `undo_last` continues to reverse operations against the correct on-disk locations, in reverse order.

## Undoing Operations

### undo_last(journal_path, plans_dir) -> dict

Revert the most recent journaled operation.

**Not an MCP tool.** As of the M1 security-hardening pass, `undo_last` is no longer registered with the server, so the agent has no way to call it. It exists purely as a plain function in `server/tools.py`, invoked directly (bypassing MCP) from the NiceGUI web UI's journal dialog (`host/web/journal.py`'s `do_undo`, opened via the run page's "Journal" toolbar button, U6) — the "Undo last operation" button, gated on `RunSession.has_open_step()` and disabled while a tool call is in flight, since `pop_last` (below) rewrites the whole journal file while the MCP server subprocess may still be appending to it. This makes undo a deliberate, user-only action. Prior to Phase 22 (W1), the Textual TUI's `JournalScreen` offered the same action; that UI is now deleted.

**Processing:**
1. Load the journal.
2. Call last() to read the most recent entry without removing it. If empty, return an error.
3. If the entry is a hard_stop, skip it and return a note.
4. Invert the operation:
   - **rename**: rename back to original name
   - **move**: move back to original directory
   - **quarantine**: move back from quarantine path to original path
   - **create_file** / **update_file**: delete the file this op wrote (an `overwrite=True` update cannot restore the content it replaced — undo only removes what this op itself wrote)
   - **create_dir**: no-op — idempotent by design, the directory is left in place rather than risk deleting something created into it since
   - **compress**: restore each original file from the archive into its recorded `src` path, then delete the zip. All targets are pre-checked for collisions before any file is written. If `deleted_originals` was `False` (originals were kept), only the zip is deleted.
   - **memory_note** (Z5): truncate the memory file back to `offset` bytes — but only after verifying the file's current size still equals `offset + bytes` (this op's own recorded write). If it doesn't (a later note was appended, or the file was hand-edited, since this op ran), refuse and leave the journal entry in place rather than risk truncating away content this op never wrote.
5. On success, call pop_last() to remove the entry from the journal.
6. Return the inverted operation.

**Edge cases:**
- If the original file no longer exists at the expected location, return an error.
- If the destination of the undo operation already exists, raise FileExistsError and do not remove the journal entry.
- Hard stops are skipped and never undone; the user must manually assess the situation.
- For compress undo: if `deleted_originals` was `True` and the archive is missing, an error is returned without removing the journal entry.
- For memory_note undo: a size mismatch (see above) returns an error without removing the journal entry or touching the file.

## Journal Module

Low-level append-only JSONL helpers in server/journal.py.

### append(journal_path: Path, entry: dict) -> None

Append a single JSON object as a line to the journal. Creates the journal file and parent directory if they do not exist.

### last(journal_path: Path) -> dict | None

Read the file, parse the last line as JSON, and return it. Returns None if the journal is empty or does not exist.

### pop_last(journal_path: Path) -> dict | None

Remove the last line from the journal file, returning it. On empty journal, returns None. This is used by undo_last to commit the reversal.
