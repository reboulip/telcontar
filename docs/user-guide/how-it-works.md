# How It Works

Telcontar manages a folder of documents that stays yours: Explorer, Office and your sync client
keep working on it. Telcontar adds a memory beside the documents, and a way to change the folder
that you control.

## Bases

A **base** is a folder that telcontar manages. `tct init` (or the setup wizard, or the app) makes
one. Its memory is the `.tct/` folder at its root:

```text
<your folder>/
├── README.md        the identity sheet, in a marked block (written by discovery)
├── .tctignore       optional exclusions, .gitignore syntax
├── _archive/        documents set aside by capitalisation, under their original folders
└── .tct/
    ├── kb.toml      identity and settings of the base
    ├── memory.md    durable instructions and decisions, in plain Markdown
    ├── profile.md   optional: the base's own profile
    ├── records/     what telcontar knows: documents, fields, graph, knowledge units
    ├── taxonomy/    the classification plans, versioned
    ├── policy/      the approval policies, versioned
    ├── plans/       one file per plan
    ├── journal/     the base history and the undo journal
    ├── notes/       notes and exported registers
    └── bin/         the trash
```

What is **costly or decided** (analysis results, your validations, taxonomies, policies, the
journal) is text in `.tct/`. It travels with the folder when you copy or sync it. What can be
**recomputed** (the search index, the knowledge graph, the text cache) lives in your
[data folder](../getting-started/configuration.md#the-data-folder) and is rebuilt when needed.

Telcontar never writes into your documents. Their metadata lives in `.tct/`.

## Scans

`tct scan` takes the inventory. For each file it records the path, the size, the dates and a
content hash. The hash is the document's identity, so telcontar follows a file that you move or
rename. Each file then has a state:

| State | Meaning |
|---|---|
| `new` | seen for the first time |
| `unchanged` | same path, same content |
| `modified` | same path, new content: a new version |
| `moved` | same content, other path |
| `missing` | tracked, no longer on disk |
| `ignored` | excluded by `.tctignore` |
| `duplicate` | same content at several paths (combines with the other states) |

While the daemon runs, it watches your open bases and rescans after a change. `tct status` shows
the result; `tct diff <date>` lists what changed since a date.

## Knowledge levels

Each document also has a **knowledge level**: what telcontar knows about it.

| Level | What telcontar knows | Cost |
|---|---|---|
| `L0` inventoried | path, size, dates, hash | none |
| `L1` pre-qualified | deductions from the name, the folder and the file's own properties (Office author, PDF title, dates) | none, local |
| `L2` skimmed | type, date, title, short summary, from an excerpt | low |
| `L3` analysed | full record, entities, concepts, knowledge units, from the whole text | high |
| `L4` validated | the required fields confirmed by you | your time |

A scan brings every document to `L1` at no cost. Only the documents that need it go higher:
`tct analyze` prepares an analysis for a model, and shows the estimate first.

**Provenance.** Each field records where its value came from (the file name, an excerpt, the whole
text, a local model, you) and how sure it is. A value you gave is never overwritten by a model: a
model's different value is kept beside it as a proposal.

**Markers** flag what needs attention, at any level:

| Marker | Meaning |
|---|---|
| `stale` | the content, the profile or the taxonomy changed since the field was produced |
| `failed` | extraction or analysis was impossible (encrypted, corrupt, ...) |
| `excluded` | you excluded the document from analysis |
| `quarantined` | set aside for a decision; the file stays where it is |
| `trashed` | a plan moved the file to the trash |

## Knowledge

Beyond the fields of each document, telcontar builds a **knowledge graph**: documents, people and
organisations, domain concepts with their aliases, and **knowledge units** (a decision, a
requirement, a lesson, ...) with the passage they come from. When two units disagree, telcontar
records a **contradiction**; only you resolve it (`tct contradictions`). A document that another
replaces is marked as superseded, and the dialogue never cites it as current.

`search` (an MCP tool) finds documents, passages, concepts, people and knowledge units in the
local index.

## Plans

Telcontar changes your folder only through a **plan**: a list of operations, each one of
`move`, `rename`, `mkdir`, `trash`, `archive` (move into an archive folder), `quarantine` (a
marker only), `write_file` (a new file, never over an existing one) and `set_category`.

1. A model (or a command) drafts the plan.
2. The **preview** simulates it and checks it: name collisions, paths too long for Windows or
   SharePoint, forbidden characters, folders left empty, marked documents.
3. You **approve** it, unless your approval mode or your policy lets it run
   ([Approval and policy](approval-policy.md)).
4. Telcontar **applies** it and writes each step to the undo journal before the next one. A plan
   that stopped half-way continues where it stopped when you apply it again.
5. You can **undo** it: `tct undo`, the app's Journal screen, or the page of the applied plan in the app. Files go back; a name that is
   taken meanwhile gets a suffix.

Two rules hold for every operation:

- **Never overwrite.** A name that is taken gets a numbered suffix (`report (2).docx`), or the
  operation is skipped.
- **Never delete.** A removed file goes to the trash.

## The trash

The trash is `.tct/bin/` inside the base. A plan's removed files go to `.tct/bin/<plan id>/`, under
their original paths.

| Command | Does |
|---|---|
| `tct restore --list` | lists the trash batches |
| `tct restore <batch>` | puts a batch (or one `--path`) back where it was |
| `tct purge <batch>` or `tct purge --older-than-days 30` | deletes batches for good, after asking |

When files have been in the trash for more than 60 days, the app's **Dashboard** says so. **Empty…** asks
you first, then deletes them for good. Change the delay, or turn the reminder off, in the app's
**Settings**. Nothing is deleted by itself.

These two purges, yours in the terminal or in the app, are the only deletion of documents in telcontar.
No AI tool can undo, restore or purge.

## Who decides

The model proposes; you decide. Some acts need **you**, in a terminal, in the app, or in a form or
view that your AI runtime shows you: approving or rejecting a plan, undoing, restoring, purging,
validating a taxonomy or a policy, validating a document's state, resolving a contradiction.

A model may always lower trust (exclude a document, write a value it read). To raise trust (a
value marked as yours, a validation), it needs your answer: in a form, or relayed from what you
just said in the chat. A headless run of the built-in runtime can never do it.

## The daemon

One local daemon serves the command line, the app and every AI runtime. It owns the bases: one
writer per base, so two clients never write at once.

- It starts when a client needs it and stops after 15 minutes with no client and no job
  (`[daemon] idle_timeout`). An open app window is a client: the app does not expire while it is open,
  and the time your computer sleeps does not count.
- Long work (a scan, an analysis, applying a plan) runs as a **job**. A job that a crash or a stop
  interrupts resumes when its base opens again, if its kind can resume (a scan can).
- It has no network port. Clients reach it through a named pipe (Windows) or a Unix socket that
  only your user can open.
- The app and the views are served on `127.0.0.1`, on a random port, with a token in the link.

`tct daemon --status` shows it; `tct daemon --stop` stops it.

## What telcontar writes for you

| Output | Where | How |
|---|---|---|
| Identity sheet | `README.md` at the base root, in a marked block | discovery |
| Notes | `.tct/notes/<name>.md` | the dialogue, on request |
| Memory | `.tct/memory.md` (appended only) | durable instructions you give |
| Registers: decisions, glossary, actors, chronology, `INDEX.md`, `manifest.json` | `.tct/notes/registers/`, or a folder of the base through a plan | `tct export` |

A file you edited by hand is never overwritten by an export: telcontar reports it as `edited` and
leaves it.

## The built-in runtime

If you have no AI runtime, telcontar has its own: the **built-in runtime**, an agent that runs in
the daemon with your model provider and key. It sees only telcontar's tools (no shell, no file
access) and has no more rights than any other AI client.

- The app's **Conversations** screen chats with it over every journey. It keeps your conversations on this
  computer, so you can come back to one.
- `tct analyze --run` and `tct ventilate --llm` run it headless, one document at a time. They show
  the estimate and ask first (`--yes` for a scheduled task). A run stops at twice the estimate, or
  at the base's `cap_tokens`.
- When your model provider limits the rate of requests, telcontar waits and tries again (up to five
  minutes for one request), and the app says so; you can press **Stop**. If the limit lasts, try again
  later: in a conversation, say "go on"; run an analysis again.
