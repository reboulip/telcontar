# Quick Start

This page takes you from a fresh install to a first plan on your own folder. It assumes you have
done the [installation](installation.md).

## 1. Run the setup wizard

```bash
tct setup
```

The wizard asks its questions, lists every change it would make, then asks "Make these
changes?" (the default is no). Each step is optional, and you can run the wizard again later.

1. **Language**: English, French or German.
2. **AI runtimes**: the runtimes found on this machine (Claude Code, Claude Desktop, VS Code,
   opencode, Hermes, Mistral Vibe). Each one you pick gets the telcontar MCP server and its skills
   ([Runtimes](../user-guide/runtimes.md)).
3. **Model access** for the built-in runtime: an OpenAI-compatible endpoint, a model and a key.
   The key goes to the OS keyring, never to a file. Skip this step if you only use an existing
   AI runtime.
4. **Local models** (optional): the machine's RAM and disk, then each model with its size, speed,
   quality and licence ([Local inference](../user-guide/local-inference.md)).
5. **A first base**: a folder and a profile. The wizard creates the base, scans it, and estimates
   what a first discovery would cost.
6. **Check**: each connected runtime has its entry, the local models verify, and the model
   provider answers.

`tct setup --dry-run` only lists the changes. The local app (`tct app`) shows the same wizard
while no language is set, and its Settings screen can open it again.

## 2. Make a folder a base

Skip this step if the wizard created your base.

```bash
tct init "C:\Users\me\Documents\Project"     # or: cd into the folder, then tct init
tct scan --kb "C:\Users\me\Documents\Project"
```

`tct init` writes only a `.tct/` folder inside the folder. It does not touch your files. The
default profile is `generic`; pick another with `--profile` (`is_it_project`, `personal_files`,
`research_papers`; see [Domain profiles](../user-guide/profiles.md)).

`tct scan` takes the inventory: every file, its size, dates and content hash, plus what can be
read without a model (file names, folders, Office and PDF properties).

```text
scan done: 3 new, 2 duplicate
```

From inside the base folder, commands find the base by themselves. From elsewhere, add
`--kb <folder>`.

## 3. Read the status

```bash
tct status
```

```text
Base « Project »  profile generic, 3 documents tracked
        new   unchanged   modified   moved   missing   ignored   duplicate
Files     3           0          0       0         0         0           2
           L0   L1   L2   L3   L4   stale   failed   exclud…   quaran…   trashed
Knowled…    0    3    0    0    0       0        0         0         0         0
              all   title   type   summary
Reliability   8 %    20 %    0 %       0 %
Suggestion: analyse the 3 new documents
Suggestion: review the 2 duplicates → tct duplicates
```

- **Files**: what the last scan saw, like `git status`.
- **Knowledge**: how much telcontar knows about each document, from `L0` (inventoried) to `L4`
  (validated by you). See [How it works](../user-guide/how-it-works.md#knowledge-levels).
- **Reliability**: how sure the known fields are.
- **Suggestions**: the next useful command.

`tct check` gives a health check: duplicates, old versions in reference folders, open
contradictions, filing, long paths and names.

## 4. Discover the folder

Discovery tells you what the folder is about while reading as little as possible. Start it in
one of these ways:

- in your AI runtime, ask "discover this folder with telcontar", or start the `discover` prompt
  of the telcontar server (in Claude Code: `/mcp__telcontar__discover`);
- in the local app (`tct app`): **Dialogue**, start from **discover**, then **Send** (this uses
  the built-in runtime and its model key);
- on Windows, right-click the folder: **Telcontar → Discover this folder** (after
  `tct install explorer`).

The assistant reads a small sample (by default 10 % of the documents, at most 30 per round),
tells you what it thinks the folder is about, and asks you to confirm or correct. Your answers
become the base's **identity sheet**, written in a marked block of the `README.md` at the root of
the folder. You can edit that block later: telcontar reads your edits back as confirmations. A
`README.md` that was there before, without telcontar's markers, is never touched.

## 5. Your first plan: duplicate copies

Ask your AI runtime to "check this base" (the `check` prompt). It lists the identical copies and
proposes a **plan** that moves the extra copies to the trash. It keeps one copy of each file.

Before the plan runs, you approve it:

- your runtime shows an approval form, or the plan view; or
- in a terminal:

```bash
tct plan preview <plan_id>    # the changes, the checks, whether approval is needed
tct plan approve <plan_id>    # asks "Approve this plan?" (default no)
tct plan apply <plan_id>
```

The copies go to `.tct/bin/<plan_id>/` inside the base. Nothing is deleted. To take the plan
back:

```bash
tct undo
```

The local app's **Journal** screen does the same with an **Undo** button.

## Next steps

- The journeys: [discovery, dialogue, taxonomy, ventilation, bundles, capitalisation,
  health check](../user-guide/journeys.md).
- When a plan runs without asking you: [Approval and policy](../user-guide/approval-policy.md).
- Where the settings live: [Configuration](configuration.md).

!!! tip "Coming from telcontar 1.x"
    A folder that holds a 1.x `.organizer/` folder must be migrated before telcontar 2 opens it:
    `tct migrate <folder>` (try `--dry-run` first). Nothing is deleted.
