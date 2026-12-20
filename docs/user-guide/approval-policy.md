# Approval and Policy

Every change to your folder is a [plan](how-it-works.md#plans). This page says when a plan waits
for you, how you approve it, and how a **policy** lets the plans you already agreed to run on
their own. Whatever runs, it is journaled, nothing is deleted, and `tct undo` takes it back.

## Approval modes

| Mode | Which plans wait for you |
|---|---|
| `always` | every plan |
| `destructive_only` | plans with a `move`, `rename`, `trash`, `archive` or `quarantine`; plans of `mkdir`, `write_file` and `set_category` alone run |
| `policy` (default) | plans that do not conform to the policy in force; with no policy in force, every plan |
| `never` | none (still journaled, still no deletion) |

Set the mode in your `config.toml`:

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

**When you validate a taxonomy.** Validating a taxonomy also puts a policy in force for it, in the
same gesture. Telcontar says so before you confirm: "Validating also puts its policy in force: sure
filings then run without asking you (the default policy sends nothing to the trash; `tct undo`
puts a change back)."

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
| `rename` | the new name is what the naming pattern gives, from fields telcontar is sure of |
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

## Unattended runs

`tct ventilate` and the right-click **Ventilate new files** never approve. Under the policy, the sure
filings apply alone and the rest wait for you in the review view. Each run prints what it did, the
operations to check, and the `tct undo` hint.
