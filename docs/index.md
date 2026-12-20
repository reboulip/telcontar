# Telcontar

Telcontar is a local knowledge-management engine for a folder of documents. Its main product is
an **MCP server**: the AI runtime you already use calls it to scan the folder, analyse documents,
search them, build a knowledge graph and propose a better filing. Telcontar keeps what it learns
in a `.tct/` folder beside your documents. Every file change is a plan that you can approve and
undo, and nothing is ever deleted.

!!! note "Pre-release"
    These pages describe telcontar 2.0, which is in pre-release (`2.0.0.dev0`). The documentation
    of telcontar 1.x lives with its code on the
    [maint/1.x](https://github.com/reboulip/telcontar/tree/maint/1.x) branch.

---

## Core ideas

| Idea | What it is |
|---|---|
| **Base** | A folder that telcontar manages. Its memory is the `.tct/` folder inside it, and it travels with the folder. |
| **Knowledge level** | What telcontar knows about a document, from `L0` (inventoried) to `L4` (validated by you). |
| **Plan** | A list of file operations (move, rename, trash, ...). You see it before it runs, and you can undo it. |
| **Trash** | `.tct/bin/` inside the base. A removed file goes there; only you can empty it. |
| **Policy** | The rules you approve for a taxonomy. A plan that follows them runs without asking you again. |
| **Profile** | A Markdown file that adapts telcontar to a kind of corpus: document types, fields, roles. |

## Three ways in

- **MCP server** (`tct mcp`): for AI runtimes. `tct install <runtime>` connects one.
- **Command line** (`tct`): status, scans, plans, undo, setup.
- **Local app** (`tct app`): a page in your browser, on `127.0.0.1` only.

All three use one local daemon, which owns the bases.

---

## Where to start

<div class="grid cards" markdown>

- **[Getting Started](getting-started/installation.md)**

    Install telcontar, run the setup wizard, and create your first base.

- **[User Guide](user-guide/how-it-works.md)**

    Bases, knowledge levels, plans and the trash; the journeys; runtimes; approval and policy.

- **[MCP Tools Reference](reference/mcp-tools.md)**

    Every tool, resource, prompt and skill of the MCP server.

- **[Developer Guide](developer/contributing.md)**

    Set up a clone, run the checks, build the views and the Windows packages.

</div>

---

## Design principles

- **Never delete.** The only deletion is your own `tct purge` of the trash.
- **Never overwrite.** A name that is taken gets a numbered suffix, or the operation is skipped.
- **Every file change goes through a plan**, and every applied plan can be undone.
- **Undo is yours.** No AI tool undoes, restores or purges.
- **Local first.** The index, the graph and the caches stay on your machine. Document text goes to
  an AI client only through `doc_text`, which applies your egress settings and logs each read.
