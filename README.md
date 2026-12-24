# telcontar

Telcontar helps an AI assistant understand, search and file a folder of documents on your own
computer. It is an **MCP server**: the AI runtime you already use (Claude Code, Claude Desktop,
VS Code, opencode and others) calls it. Telcontar keeps what it learns in a `.tct/` folder beside
your documents, like `.git/` beside code.

With it, your assistant can scan the folder, analyse documents, answer questions with sources, find
duplicates and old versions, and propose a better filing.

Every file change is a **plan**: you see it before it runs, and you can undo it after. Telcontar
never deletes a document: a removed file goes to a trash inside the folder.

> [!NOTE]
> 2.0 is in pre-release: `develop` carries version `2.0.0.dev0`. The 1.x code and its
> documentation live on the [maint/1.x](https://github.com/reboulip/telcontar/tree/maint/1.x)
> branch.

## One engine, three ways in

All three talk to one local daemon. The daemon starts when needed and stops when idle.

| Way in | Command | For |
|---|---|---|
| MCP server | `tct mcp` | AI runtimes. `tct install <runtime>` connects one for you. |
| Command line | `tct` | Status, scans, plans, undo, setup, scripts. |
| Local app | `tct app` | A page in your browser, served on `127.0.0.1` only: bases, dashboard, dialogue, plans, reviews, journal, settings. |

## Install

- **Windows (x64 or ARM64):** the per-user MSI (no administrator rights) or the zip of the
  [latest release](https://github.com/reboulip/telcontar/releases/latest).
- **Any OS with Python 3.12 or later:** `uv tool install telcontar`, or
  `uv tool install "telcontar[local]"` to run small models on your CPU.
- **Claude Desktop on Windows:** the `.mcpb` extension of the release.

Details, checks and removal: [Installation](docs/getting-started/installation.md).

## First run

```bash
tct setup
```

The setup wizard asks your language, connects the AI runtimes it finds, stores a model key in the
OS keyring if you want the built-in runtime, offers the local models, and creates a first base.
It lists every change before it makes one.

Then, in a folder that is a base:

```bash
tct status        # what telcontar knows about this folder
tct check         # duplicates, old versions, contradictions, filing, names
tct app           # open the local app
```

## Documentation

- [Quick start](docs/getting-started/quickstart.md)
- [How it works](docs/user-guide/how-it-works.md) and [journeys](docs/user-guide/journeys.md)
- [Connect an AI runtime](docs/user-guide/runtimes.md)
- [Approval and policy](docs/user-guide/approval-policy.md)
- [Configuration](docs/getting-started/configuration.md) and
  [enterprise deployment](docs/user-guide/enterprise.md)
- [MCP tools reference](docs/reference/mcp-tools.md)
- [Contributing](docs/developer/contributing.md)

## Code signing

Windows release files are not code-signed yet, so SmartScreen can warn: choose **More info**, then
**Run anyway**. Each file has a `.sha256` file and a build provenance attestation to
[check it](docs/getting-started/installation.md#verify-a-download).

## Privacy

- Telcontar sends no telemetry and collects no usage data.
- An AI client gets document text through one tool only, `doc_text`. It applies your
  [egress settings](docs/getting-started/configuration.md#egress-and-sensitivity) and logs each read
  on your machine. The AI runtime then sends what it read to its own model provider. In local-only
  mode, only the runtimes you declared local get text.
- Telcontar itself uses the network for what you set up: the model provider of the built-in
  runtime, and model downloads from Hugging Face or your mirror.
- When the app opens, it asks GitHub for the list of releases, to tell you about a new version. It
  sends nothing about you. You can turn this off in Settings → Version.
- The daemon has no network port. The app listens on `127.0.0.1` only.

## Licence

[Apache-2.0](LICENSE).
