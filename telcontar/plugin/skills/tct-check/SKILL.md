---
name: tct-check
description: Health check of a telcontar knowledge base (duplicates, old versions, contradictions, filing, names, folders to read again). Use it when the user asks what needs care or to tidy a folder. Nothing is ever deleted; the user approves every plan and can undo it.
---

# tct-check — the health of a base, and the duplicate cleanup

Use this skill when the user asks to tidy a folder of documents, to find duplicates, or runs the
`check` prompt of the telcontar MCP server.

## Rules

- Never delete. A cleanup plan moves copies to the trash (`.tct/bin/`); the user can restore them.
- You cannot approve a plan: the user does. Do not try to get around that, and never ask the user
  for the `confirm_token`.
- Answer briefly: a short summary first, lists and details only when the user asks. Do not
  explain tokens, forms, modes or policies: say in one line what waits for the user, and where.
- Keep the canonical copy of each group. If the user prefers another copy, follow them.

## The check

1. Call `kb_status`. If it says files are new or changed, call `kb_scan` and poll `job_status`
   until the scan ends.
2. Call `kb_read` with the view `check` (or read the resource `tct://kb/check`), or run `tct check --json` in a terminal. It changes nothing.
3. Tell the user, in a few lines, what was found, most useful first, and what was not checked.
   Give the full list of findings only when the user asks.
   Each finding names the skill that deals with it: `tct-bundles` for old versions and
   contradictions, `tct-ventilate` for documents outside the filing plan, `tct-analyse-document`
   for weakly read folders. For names, propose a naming convention: see "Names" below.
4. Deal only with what the user chooses. For exact duplicates, follow the steps below.

## Names

When the user has approved a convention already, call `naming_apply` for the whole base and go to step 3.

1. Choose one pattern from the fields the documents have, such as `{date:%Y-%m-%d} {type} {title}`.
   Keep it short. A document that lacks a field of the pattern keeps its name.
2. Call `policy_propose` with `naming` only, and a one-sentence `rationale`. The user sees names
   before and after, then approves. If they want another form, correct the pattern and propose again.
   Without the MCP tools: `tct rename --pattern "<pattern>"`, which the user runs in a terminal.
3. Once approved, telcontar renames at once. The user has no plan to read. If `renamed` (or the
   answer of `naming_apply`) has `approval_required`, their settings ask for each plan: call `plan_preview`, then `plan_apply`.
   Else follow its `job_id` with `job_status`.
4. Report: how many files were renamed, how many keep their name and why (`left_aside`), the least
   sure names to check (`least_sure`), and that `tct undo` puts all the old names back.

## Duplicate cleanup

1. Call `kb_status`. If it says files are new or changed, call `kb_scan` and poll `job_status`
   until the scan ends.
2. Get the groups of identical files:
   - with the MCP tools: `kb_duplicates`;
   - or in a terminal: `tct duplicates --json`.

   Each group has a `canonical` copy (the one in the most populated folder, then the oldest file,
   then the shortest path) and its `copies`. No group: tell the user the base has no exact
   duplicates and stop.
3. Show the user a short summary: how many groups, how many extra copies, three examples.
4. Create the plan: `plan_create` with a clear title and a `rationale` (one or two sentences: the
   principle of the change, not a list of files: the user reads it), then `plan_add_ops` with one
   operation per non-canonical copy:

   ```json
   {"op": "trash", "doc": "<doc_id of the copy>", "reason": "exact_duplicate_non_canonical"}
   ```

   Send the operations in batches of at most 500. A plan holds at most 10,000 operations: for more
   copies, make several plans, one after the other.
5. Call `plan_preview`. Read `checks` and `counts`. If `ok` is false, fix the plan or tell the
   user what is wrong. Do not apply a plan with errors.
6. Tell the user what the plan does, in one or two sentences. Then call `plan_apply` with the
   `plan_id` and the `confirm_token` of the preview: the user approves it or not. If the answer is
   `approval_required`, say in one line where it waits: in the app (`tct app`), or with
   `tct plan approve <plan_id>` in a terminal; the user asks you again
   after. If the answer is `plan_not_approved`, the plan stays pending: do not ask again unless the
   user asks.
7. Follow the job with `job_status`. Report how many files moved to the trash. Tell the user
   that `tct undo` puts everything back.

When documents have no text or stay badly known, say that the user can read and describe them one by one
in the app: Reviews, then Documents to read yourself.
