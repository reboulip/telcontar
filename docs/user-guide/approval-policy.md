# Approval and Policy

Every change to your folder is a [plan](how-it-works.md#plans). This page says when a plan waits
for you, how you approve it, and how a **policy** lets the filings you agreed to run on their own.
Whatever runs is journaled, deletes nothing, and can be taken back with `tct undo`, or in the app with the **Undo** button of the applied plan.

## Approval modes

| Mode | Which plans wait for you |
|---|---|
| `always` | every plan |
| `destructive_only` | plans with a `move`, `rename`, `trash`, `archive` or `quarantine`; plans of `mkdir`, `write_file` and `set_category` alone run |
| `policy` (default) | plans that do not conform to the policy in force; with no policy in force, every plan |
| `never` | none (still journaled, still no deletion) |

Set the mode in the app (**Settings → Your approval**), or in your `config.toml`:

```toml
[approval]
mode = "policy"
```

Strictness goes `always` > `destructive_only` > `policy` > `never`. A base can ask for a stricter
mode in its `.tct/kb.toml` (`approval_mode = "always"`), never a looser one, so a folder that a
colleague shares cannot switch your protection off. An administrator can impose a minimum
([Enterprise deployment](enterprise.md)). No environment variable and no tool argument changes the
mode.

## Approving a plan

When a plan waits for you, you approve it in one of these places. Each shows what the plan does
first.

- **A form in your AI runtime.** When the model applies a plan, the runtime shows a short form:
  the number of operations of each kind, the checks, and the reason the assistant gave. No file is
  erased, and the plan can be undone.
- **The plan view**: in a runtime that shows MCP Apps, or in the app's **Plans** screen. It lists
  the changes, the checks and the trees before and after. You can **approve**, **amend** (drop
  operations, or send a move to another category folder) or **reject** the plan with a note.
- **The terminal:**

  ```bash
  tct plan preview <plan_id>
  tct plan approve <plan_id>    # asks "Approve this plan?"; the default is no
  tct plan apply <plan_id>
  ```

  `tct plan approve` needs you at a terminal. It has no `--yes` option.

A runtime without form support gets "approval required" and tells you the plan id: approve it in
the app or with `tct plan approve`. A plan that changes after you saw it must be previewed and
approved again. A rejected plan does not run in any mode until you amend or approve it.

No AI tool can approve a plan by itself. The built-in runtime, in a headless run, declines every
approval request.

## The policy

A **policy** writes down the rules you agree with for one taxonomy version: where documents may go,
which names they get, what may go to the trash. A plan whose every operation **conforms** to the
policy in force runs without asking you, with full undo. One operation that does not conform makes
the whole plan wait.

### How a policy comes in force

**When you validate a taxonomy**, telcontar also puts a policy in force for it. It says so before
you confirm.

- If a policy is already in force for an older version, its rules carry over to the new taxonomy.
- Otherwise the **default policy** applies: quarantine only documents whose extraction failed, no
  trash criteria, filings from a confidence of 0.9, and a control sample of 10 %.
- If you revoked the newest policy, validating puts none in force: your revocation wins.

**From a proposal.** A model can propose other rules (`policy_propose`). You approve them in the
form, in the plan view, or with `tct policy approve` (at a terminal).

```bash
tct policy show       # the mode, and the policy in force (else the newest)
tct policy revoke     # no policy in force any more: every plan waits for you again
```

Policies are versioned files in `.tct/policy/`. A policy is in force **on this machine** only: the
approval is recorded in your data folder, with a digest of the policy and its taxonomy. A policy
file that someone edits, or a policy approved on another machine, is not in force here until you
approve it.

### What conforms

| Operation | Conforms when |
|---|---|
| `move`, `set_category` | the document's filing says this category, and it is sure enough (see below) |
| `mkdir` | it creates a category folder of the taxonomy, or a parent of one |
| `rename` | the new name is what the naming pattern gives, from fields that are sure enough (see [A naming convention](#a-naming-convention)) |
| `trash` | the reason is a criterion of the policy that telcontar can check: an identical copy that is not the kept one, an empty file, an Office temporary file, a system file (`Thumbs.db`, `desktop.ini`, ...) |
| `quarantine` | the reason is a failed extraction |
| `write_file` | it writes under `.tct/notes/` |
| `archive` | never |

**Sure enough.** A filing comes from a stage: rules, neighbours, the local classifier, a model, or
you. It conforms when its confidence reaches the policy's threshold (0.9 by default) and the floor
of its stage. Before a calibration, rules and neighbours have a floor of 0.9 and the local
classifier never conforms. `tct ventilate --calibrate` measures each stage against the filings
you chose, and sets its floor from that.

**Control sample.** For every plan that runs under the policy, telcontar lists a few operations
for you to check afterwards (10 % by default, at least 3). `tct plan preview` and the plan's
approval record show them. The sample blocks nothing.

### A naming convention

You can approve a naming convention on its own, with no folder plan. A model proposes it and only
you approve it. If a policy is already in force, only its naming and its rename confidence change:
its other rules stay. When you later validate a taxonomy, your convention stays, with the default
policy.

From then on:

- A field counts from a confidence of 0.8 (by default), even when a model read it in the document.
- `{type}` is written as the name of the type, in the language of the base (else yours, else
  English) at the time of the proposal.
- A plan of renames only, all following the convention, does not wait for you in `policy` or
  `destructive_only` mode. It waits in `always` mode, and when your administrator imposes `always`
  or `destructive_only`.
- Another name, a missing field or a field below the threshold always waits for you.

A convention you approved before keeps its old rules: `{type}` is the id of the type, and a field a
model filled never counts. Approve it again to get the new ones.

### Rename by a convention {#rename-by-a-convention}

**From a conversation.** Ask the assistant to check the base, or to tidy the names. It proposes one
convention. The form says how many documents would be renamed, shows up to three names before and
after, and how many documents keep their name. Once you approve, telcontar renames at once: you have no
plan to read. To get another form of name, say so, and the assistant proposes again. A proposal that also
names a folder plan renames nothing when you approve it in the form.

**From the app.** In **Conversations**, choose **See how the base is doing**. A proposal that is not
approved yet is also under **Plans**. The page of the proposal (also shown by Claude Desktop) lists
examples and how many documents keep their name. Its button is **Approve and rename N files**. It then
lists the least sure names to check, and how to undo.

In both cases, when your settings ask you about each plan (`always` mode, or your administrator's
rule), the renames wait for you like any other plan.

**From the dashboard.** Once the convention is approved, the app's **Dashboard** says how many files do
not follow it. **Apply the naming convention** renames them, then offers **Undo**. When the plan must
wait for you, the button opens it.

**From the command line.** Give the convention once:

```bash
tct rename --pattern "{date:%Y-%m-%d} {title}"
```

It shows some new names and how many documents change, asks you to approve the convention, then
renames. It needs you at a terminal and has no `--yes`. Afterwards, `tct rename` alone renames what
does not follow the convention yet. Documents with a missing or unsure field keep their name, and it
says how many. Take a run back with `tct undo <plan id>`. In `always` mode the plan waits for you.

**Documents added later** get their name when they are filed: the plan of `tct ventilate`, or of the
assistant, moves and renames them together. A document with a missing or unsure field is filed and keeps
its name. A new document that stays unfiled gets its name too, and one filed before it was analysed gets
it at the next filing. The older documents keep theirs: `tct rename`, or the dashboard button, applies the
convention to the whole base.

**One limit.** Two versions of a document with the same title get the same name from the convention, so
the second one gets " (2)". A version mark that was in the old file name is lost, unless the pattern has
a field for it. `tct undo` puts the old names back.

## Plans that carry out your own decisions

In every mode except `always`, a plan needs no other approval when it only carries out decisions
you already took:

- moving to the trash the `duplicate` members of a bundle you validated, or a document you judged
  of no value;
- archiving (to `_archive/<its folder>`) the `superseded` members of a bundle you validated, or a
  document you judged contextual.

Telcontar checks each operation against your decisions again when the plan runs. If a document's
content changed since you decided, the plan waits for you. A model's word in the chat alone never
counts as such a decision.

When you validate a bundle in a view, telcontar makes and applies this plan itself (see
[Bundles](journeys.md#bundles)).

## Unattended runs

`tct ventilate` and the right-click **Ventilate new files** never approve a plan. Under the policy,
the sure filings apply alone and the rest wait for you in the review view. See
[Ventilation](journeys.md#ventilation).
