# Runtimes

An **AI runtime** is the program where you talk to a model: Claude Code, Claude Desktop, VS Code
with Copilot, opencode and others. Telcontar plugs into it as an MCP server (`tct mcp`), with
**skills** that teach the model each journey. The runtime brings the model; telcontar brings the
memory, the tools and the guardrails.

## Supported runtimes

| Runtime | Id | Support |
|---|---|---|
| Claude Code | `claude-code` | official |
| Claude Desktop (and Cowork) | `claude-desktop` | official |
| VS Code with Copilot | `vscode` | official |
| opencode | `opencode` | official |
| Hermes Agent | `hermes` | community |
| Mistral Vibe | `vibe` | community |

Mistral Vibe Work cannot reach a local MCP server: it takes remote servers only.

With no runtime, use the **built-in runtime** of the app ([How it works](how-it-works.md#the-built-in-runtime)).

## Connect a runtime

`tct setup` offers each runtime it finds. You can also do it yourself:

```bash
tct install --list                 # each runtime: found on this machine? connected?
tct install claude-code --dry-run  # show the changes, write nothing
tct install claude-code opencode   # connect one or more
```

`tct install` works for your user only and needs no administrator rights. It writes:

- the `telcontar` server entry (command `tct`, argument `mcp`) in the runtime's config file;
- the skills, for the runtimes that have a skills folder: Claude Code (`~/.claude/skills`),
  opencode (`~/.config/opencode/skills`) and Hermes (`~/.hermes/skills`).

| Runtime | Config file |
|---|---|
| Claude Code | `~/.claude.json` |
| Claude Desktop | `claude_desktop_config.json` in the `Claude` folder of your app-data folder (`%APPDATA%` on Windows, `~/Library/Application Support` on macOS; some Windows installs use [another folder](#claude-desktop-config-windows)) |
| VS Code | `Code/User/mcp.json` in your app-data folder |
| opencode | `~/.config/opencode/opencode.json` |
| Hermes Agent | `~/.hermes/config.yaml` |
| Mistral Vibe | `~/.vibe/config.toml` |

Before it changes a file, `tct install` copies it to a timestamped backup in the data folder
(`install/backups/`). It keeps every other key of the file. A second run changes nothing.

The entry holds the **full path** of the `tct` that ran the install, because a runtime started
outside a terminal may not find `tct` on its PATH. Use `--command <program>` to write another one.

**Deny rules.** A runtime with a shell can still delete files: telcontar only guards what goes
through it. For Claude Code and opencode, `tct install` prints deny rules for delete commands
(`rm`, `rmdir`, `del`, `Remove-Item`, ...) and where to paste them. It never writes them for you.

### Known limits

- Close Claude Code before you install: a running Claude Code rewrites `~/.claude.json`.
- A JSON config file with comments, or not plain JSON, is left alone: `tct install` prints the
  entry for you to paste. So does a Hermes file that already has a `mcp_servers:` key.
- Telcontar does not edit a skill file that exists and differs from its own: it reports it.
- The config formats come from each vendor's documentation. opencode's is confirmed on Windows; a
  first real install confirms the others.

### Claude Desktop on Windows: where the config is {#claude-desktop-config-windows}

Some Windows installs of Claude Desktop, the Microsoft Store version among them, do not read
`%APPDATA%\Claude`. `tct install` finds the folder by itself: it takes the first of these that
exists.

1. `%LOCALAPPDATA%\Claude-Data\claude_<id>\`
2. `%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\Claude\`
3. else `%APPDATA%\Claude\`

### Approve telcontar's tools once {#approve-tools}

Claude Desktop asks before it uses a tool for the first time. In the settings of the extension or
connector, you can set each tool to always be allowed. We recommend it for the tools that only read
(telcontar marks them as read-only). For the others, the choice is yours: this setting does not
change telcontar's own [approval of plans](approval-policy.md), so a plan that needs your approval
still waits for it. In Claude Code, a permission rule in its settings names a tool as
`mcp__telcontar__<tool>`.

## Disconnect a runtime

```bash
tct uninstall claude-code
```

It removes exactly what `tct install` wrote. If the config file is unchanged since, the backup
comes back byte for byte. If you edited it since, only the `telcontar` entry leaves it. A skill
file leaves only if it is still the one telcontar wrote. `tct uninstall --all` disconnects every
runtime at once ([Uninstall](../getting-started/installation.md#uninstall)).

## Other ways to connect

- **Claude Desktop extension.** The Windows release has a `.mcpb` extension that carries its own
  telcontar. The format is open, but we test it in Claude Desktop only ([Installation](../getting-started/installation.md#claude-desktop-extension-mcpb)). Use
  it or `tct install claude-desktop`, not both.
- **Claude Code plugin.** The repository is also a Claude Code plugin marketplace: the
  `telcontar` plugin holds the server entry and the skills. It needs `tct` on your PATH. It is not
  yet checked in a real Claude Code.

## Which base the server uses

A tool call can name a base (`kb`: a base id or an absolute path). Without one, the server uses,
in order: the `--kb` option of `tct mcp`, the base that holds the runtime's current folder, or the
only open base. The server speaks the base's language, else yours.

## Windows right-click menu

```bash
tct install explorer
```

This adds a **Telcontar** submenu when you right-click a folder, or the empty space of a folder.
On Windows 11 it is under **Show more options**. It writes keys under your user's registry
(`HKCU\Software\Classes\Directory\shell` and `Directory\Background\shell`), with no administrator
rights.

| Entry | Does |
|---|---|
| **Open dashboard** | opens the app on the dashboard of the base that holds the folder (else the list of bases) |
| **Discover this folder** | makes the folder a base if no base holds it, scans it, and opens the app's conversations on discovery |
| **Ventilate new files** | scans the base and files the folder's documents with the local stages only; it needs an existing base, and a base with a taxonomy (without one, it opens the app on the taxonomy journey, where your agent builds it) |
| **Open in my agent** | starts, in the folder, the first connected runtime found on your PATH (Claude Code, opencode, VS Code, Hermes, Vibe) |

No entry calls a model by itself. A console window shows the result and waits for Enter after
**Discover** and **Ventilate**.

The labels follow your language at install time (the language of Windows when you set none); run
`tct install explorer` again after you change it. `tct uninstall explorer` removes the submenu, unless you edited its keys since.

!!! tip
    On Windows 11, **Shift** + right-click opens the full menu directly.
