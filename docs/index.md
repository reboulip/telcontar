# Telcontar

Telcontar helps an AI assistant understand, search and file a folder of documents on your own
computer. It is an **MCP server**: the AI runtime you already use calls it to scan the folder,
analyse documents, answer questions with sources and propose a better filing. Telcontar keeps what
it learns in a `.tct/` folder beside your documents.

!!! note "2.0 is a beta"
    It is complete, and a small group of people is trying it on real folders. Keep a copy of the
    documents that matter, and [tell us](https://github.com/reboulip/telcontar/issues/new/choose) what goes
    wrong. The documentation of telcontar 1.x lives with its code on the
    [maint/1.x](https://github.com/reboulip/telcontar/tree/maint/1.x) branch.

---

## Core ideas

| Idea | What it is |
|---|---|
| **Base** | A folder that telcontar manages. Its memory is the `.tct/` folder inside it, and it travels with the folder. |
| **Knowledge level** | What telcontar knows about a document, from `L0` (inventoried) to `L4` (validated by you). |
| **Plan** | A list of file operations (move, rename, trash, ...). Every file change goes through one. You see it before it runs, and you can undo it. |
| **Trash** | `.tct/bin/` inside the base. A removed file goes there. Only you can empty it, with `tct purge`: that is the only deletion in telcontar. |
| **Policy** | The rules you approve for a taxonomy. A plan that follows them runs without asking you again. |
| **Profile** | A Markdown file that adapts telcontar to a kind of corpus: document types, fields, roles. |

## Three ways in

- **MCP server** (`tct mcp`): for AI runtimes. `tct install <runtime>` connects one.
- **Command line** (`tct`): status, scans, plans, undo, setup.
- **Local app** (`tct app`): a page in your browser, on `127.0.0.1` only.

All three talk to one local daemon, which starts when needed and stops when idle.

---

## Where to start

<div class="grid cards" markdown>

- **[Getting Started](getting-started/installation.md)**

    Install telcontar, run the setup wizard, and create your first base.

- **[User Guide](user-guide/how-it-works.md)**

    How a base works, what you can do with it, how to connect a runtime, when a plan waits for you.

- **[MCP Tools Reference](reference/mcp-tools.md)**

    Every tool, resource, prompt and skill of the MCP server.

- **[Developer Guide](developer/contributing.md)**

    Set up a clone, run the checks, build the views and the Windows packages.

</div>

---

## Design principles

- **Never delete.** A removed file goes to the trash.
- **Never overwrite.** A name that is taken gets a numbered suffix, or the operation is skipped.
- **You decide.** No AI tool approves a plan by itself, undoes, restores or purges.
- **Local first.** The index, the graph and the caches stay on your machine. An AI client gets
  document text only through `doc_text`, which applies your egress settings and logs each read.
