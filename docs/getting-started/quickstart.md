# Quick Start

This page takes you from a fresh [install](installation.md) to a first plan on your own folder.

There are three ways to use telcontar. They share the same bases, so you can start with one and go on
with another.

| Way | For you if | You need |
|---|---|---|
| **Your AI assistant** (Claude Code, Claude Desktop, VS Code, opencode, ...) | you already work with one: you ask, it does the work with telcontar's tools | the assistant's own model |
| **The telcontar app** | you want pages and buttons, and no other program | nothing to look and decide; a model key for the dialogue |
| **The command line** | you like a terminal, or you write scripts | nothing |

## 1. Set up

Open **Telcontar** in the Windows Start menu, or run `tct app`: the first time, the app shows the setup
wizard. `tct setup` asks the same questions in the terminal. You can skip any step, and run the wizard
again later (**Settings → Run the setup again**).

1. **Language**: English, French or German.
2. **AI runtimes**: the runtimes found on this machine. Each one you pick gets the telcontar MCP server
   and its skills ([Runtimes](../user-guide/runtimes.md)).
3. **Right-click menu** (Windows only): a Telcontar menu on the folders of Windows Explorer
   ([Installation](installation.md#explorer-menu)).
4. **Model access** for the app's conversations: an OpenAI-compatible endpoint, a model and a key. The key
   goes to the OS keyring, never to a file. Skip this step if you only use an AI assistant.
5. **Local models** (optional): each model with its size, speed, quality and licence
   ([Local inference](../user-guide/local-inference.md)).
6. **A first base**: a folder and a kind of documents. A **base** is a folder that telcontar knows. The
   wizard scans it, and estimates what a first discovery would cost.
7. **Check**: each connected runtime has its entry, the local models are intact, the model answers.

The wizard lists every change before it makes one. Your files stay where they are: telcontar only adds a
`.tct/` folder beside them.

!!! tip "Coming from telcontar 1.x"
    When you open a folder that 1.x organised, telcontar offers to migrate it: say yes, and it takes over
    what 1.x knew. No document moves and nothing is deleted. `tct migrate <folder> --dry-run` shows the
    result first. The wizard also starts from the model and the key that 1.x used.

## 2. Discover the folder

Discovery tells you what the folder is about while reading as little as possible: a small sample (by
default 10 % of the documents, at most 30 per round). The assistant says what it thinks the folder is
about, and asks you to confirm or correct. Your answers become the base's **identity sheet**, in a marked
block of the `README.md` at the root of the folder. A `README.md` that was there before, without
telcontar's markers, is never touched.

=== "Your AI assistant"

    Ask: "discover this folder with telcontar". In Claude Code you can also start the prompt
    `/mcp__telcontar__discover`.

=== "The app"

    Open the base, then **Conversations**. Start from **Discover the base**, then **Send**. This uses the model you gave
    in the wizard or in Settings.

    ![The Conversations screen of the app](../assets/screenshots/dialogue.png)

=== "The command line"

    ```bash
    cd "C:\Users\me\Documents\Project"
    tct init        # if the wizard did not make this folder a base
    tct scan        # the inventory: files, dates, properties; no model
    tct status
    ```

    A discovery needs a model: do it from your assistant or the app. On Windows you can also right-click
    the folder: **Telcontar → Discover this folder** (with the menu from the setup, or after `tct install explorer`).

## 3. See where the base stands

=== "Your AI assistant"

    Ask: "where does this base stand?", or "check this base" for duplicates, old versions, open
    contradictions, filing, long paths and names.

=== "The app"

    The **Dashboard** says what waits for your decision, the next useful steps, and how far you can trust
    the documents.

    ![The Dashboard screen of the app](../assets/screenshots/dashboard.png)

=== "The command line"

    ```bash
    tct status
    tct check       # duplicates, old versions, contradictions, filing, names
    ```

    ```text
    Base « Project »  profile generic, 165 documents tracked
    ╭─────────────┬────────────────────────────────────────────────────────────────────────╮
    │ Files       │ new 8       unchanged 130   modified 5   moved 10   missing 5          │
    │             │ ignored 7   duplicate 18                                               │
    ├─────────────┼────────────────────────────────────────────────────────────────────────┤
    │ Knowledge   │ L0 0       L1 153       L2 0            L3 0        L4 0   stale 0     │
    │             │ failed 0   excluded 0   quarantined 0   trashed 0                      │
    ├─────────────┼────────────────────────────────────────────────────────────────────────┤
    │ Reliability │ all 29 %      title 54 %   type 0 %   summary 0 %   date 59 %          │
    │             │ author 56 %                                                            │
    ╰─────────────┴────────────────────────────────────────────────────────────────────────╯
    Suggestion: analyse the 8 new documents
    Suggestion: review the 18 duplicates → tct duplicates
    ```

    From inside the folder, commands find the base by themselves. From elsewhere, add `--kb <folder>`.

- **Files**: what the last scan saw, like `git status`.
- **Knowledge**: how much telcontar knows about each document, from `L0` (inventoried) to `L4`
  (validated by you). See [How it works](../user-guide/how-it-works.md#knowledge-levels).
- **Reliability**: how sure the known fields are.

## 4. Your first plan

Every change to your files is a **plan**. You see it before it runs. Start with the duplicate copies: ask
your assistant to "check this base", or start from **See how the base is doing** in the app's conversations. It lists the identical copies and proposes a
plan that moves the extra ones to the trash. One copy of each file stays.

=== "Your AI assistant"

    It shows an approval form, or the plan as a page. Nothing runs before your yes.

=== "The app"

    Open **Plans**, then the plan: what goes where, then **Approve and apply** or **Reject**.

    ![A plan in the app](../assets/screenshots/plan.png)

=== "The command line"

    ```bash
    tct plan preview <plan_id>    # the changes, the checks, whether approval is needed
    tct plan approve <plan_id>    # asks "Approve this plan?" (default no)
    tct plan apply <plan_id>
    ```

The copies go to the trash, `.tct/bin/<plan_id>/` inside the base. Nothing is deleted. To take the plan
back: **Undo** in the app's **Journal**, or `tct undo`.

## Next steps

- The journeys: [discovery, conversations, taxonomy, ventilation, bundles, capitalisation,
  health check](../user-guide/journeys.md).
- When a plan runs without asking you: [Approval and policy](../user-guide/approval-policy.md).
- Where the settings live: [Configuration](configuration.md).
