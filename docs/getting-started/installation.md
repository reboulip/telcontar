# Installation

Telcontar runs on Windows, Linux and macOS. On Windows you can use a package with no Python to
install. Everywhere, you can install it with [uv](https://docs.astral.sh/uv/).

| You want | Take |
|---|---|
| Windows, no Python, `tct` on your PATH | the [MSI](#windows-msi) |
| Windows, no installer (or MSI refused by your PC) | the [zip](#windows-zip) |
| Claude Desktop only, on Windows | the [MCPB extension](#claude-desktop-extension-mcpb) |
| Any OS, or the latest code | [uv](#with-uv-any-os) |

After the install, a setup wizard asks what you want. It is the same one in three places: open
**Telcontar** in the Windows Start menu, run `tct app`, or run `tct setup` to answer in a terminal. The
app shows it the first time you open it. See the [quick start](quickstart.md).

!!! warning "On a work PC"
    Have the installation approved by your IT team before you start, whichever package you take. The
    files are not code-signed, and telcontar gives your documents' text to an AI model. This page says
    how each package behaves, not that your organisation allows it: installing without its agreement
    is at your own risk. For your IT team: [Enterprise deployment](../user-guide/enterprise.md).

---

## Windows packages

Each release has its Windows files for **x64** and **ARM64**. Take the one that matches your PC
(Settings → System → About → System type). They are attached to the
[release page](https://github.com/reboulip/telcontar/releases) only when the whole Windows build
passed.

| File | What it is |
|---|---|
| `telcontar-<version>-windows-<arch>.msi` | Installer for your user only. No administrator rights. |
| `telcontar-<version>-windows-<arch>.zip` | The same program, no installer. |
| `telcontar-<version>-windows-<arch>.mcpb` | Extension for Claude Desktop. |

Each file has a `.sha256` file beside it. See [Verify a download](#verify-a-download).

The packages hold the program `tct.exe` and everything it needs, including the code for local
models (the model weights download later, when you ask for them).

### The files are not code-signed

Windows SmartScreen can show "Windows protected your PC" when you open a file:

1. Choose **More info**.
2. Choose **Run anyway**.

On a managed PC, an application-control policy can block unsigned programs. That is your
organisation's choice: ask your IT team.

The first start is slow: Microsoft Defender scans the program the first time it runs. Later
starts are fast.

### Windows blocks a base in Documents {#protected-folders}

Windows can protect Documents, Desktop and Pictures against ransomware, also when OneDrive holds them
("Controlled folder access"). A program that Windows does not know cannot write there, so telcontar cannot
make a base: the error is `write_refused` (in 2.0.0, `internal`). The app then shows
**Allow telcontar**: click it, and say yes to Windows. In a terminal, run `tct allow-folders`. By hand:

1. Open **Windows Security → Virus & threat protection → Ransomware protection**.
2. Choose **Allow an app through Controlled folder access**, and add
   `%LOCALAPPDATA%\Programs\Telcontar\tct.exe` (with the zip, the `tct.exe` you run). Windows asks for
   administrator rights.
3. Run `tct daemon --stop`, then open telcontar again: Windows reads the permission when a program starts.

Or keep the base in a folder outside the protected ones. On a managed PC, ask your IT team.

### Windows MSI

Open the `.msi` file. It installs for your user only:

- the program goes to `%LOCALAPPDATA%\Programs\Telcontar`;
- that folder is added to your user `PATH`, so `tct` works in a **new** terminal;
- a **Telcontar** entry in the Start menu opens the local app (`tct app`).

If you see "This installation is forbidden by system policy" (**error 1625**), your PC lets only
administrators install MSI packages. This is common on managed PCs: ask your IT team to deploy the MSI,
or to approve the zip. On a PC of your own, use the zip.

To upgrade, see [Update](#update).

### Windows zip

The zip needs no installer. In a company, have it approved by your IT team like any other program.

Unzip it anywhere. It holds a folder `telcontar-<version>-windows-<arch>` with `tct.exe`. Run
`tct.exe` from that folder, or add the folder to your `PATH` yourself.

### Claude Desktop extension (MCPB)

An `.mcpb` file is a local MCP server packed with its description. The
[format is open](https://github.com/modelcontextprotocol/mcpb), so other programs can read it. We test
ours in Claude Desktop only: for the other runtimes, use `tct install`
([Runtimes](../user-guide/runtimes.md)).

Take the `.mcpb` file of your architecture, then use one of these ways:

- double-click the file (the simplest);
- or drag it into the Claude Desktop window;
- or in Claude Desktop, open **Settings → Extensions → Advanced settings → Install Extension**. In
  recent versions: **Settings → Desktop app**, then **Manage** next to **Extensions**.

Then see [Approve telcontar's tools once](../user-guide/runtimes.md#approve-tools). The extension
runs `tct.exe mcp` from its own copy of telcontar. It does not put `tct` on your PATH: for the command line and the app, install the MSI
or the zip too.

Use the extension **or** `tct install claude-desktop`, not both, or Claude Desktop gets two
telcontar servers.

---

## With uv (any OS)

[Install uv](https://docs.astral.sh/uv/getting-started/installation/) first. uv finds or downloads
a Python for you. Telcontar runs on Python 3.14 and 3.15; the `local` extra below stops at 3.14, because
ONNX Runtime has no 3.15 package yet.

```bash
uv tool install telcontar
```

To also run small models on your CPU ([local inference](../user-guide/local-inference.md)):

```bash
uv tool install "telcontar[local]"
```

You can also install the wheel attached to a release:

```bash
uv tool install ./telcontar-<version>-py3-none-any.whl
```

On Windows ARM64, uv builds one dependency (`relate-db`) from source: the machine needs a Rust
toolchain. The ARM64 MSI and zip need none.

Check the install:

```bash
tct --version
tct install --list     # the AI runtimes found on this machine
```

To work on telcontar itself, see [Contributing](../developer/contributing.md).

## Right-click menu on Windows {#explorer-menu}

A **Telcontar** menu on folders in Windows Explorer: open the dashboard, discover the folder, file the new
files, open it in your agent. On Windows 11 it is under **Show more options**. The setup offers it (the
app and `tct setup`), in your language. You can also add or remove it yourself:

```bash
tct install explorer
tct uninstall explorer
```

---

## Verify a download

Each release file has two proofs:

- a **`.sha256` file**, `<hash>  <file name>`;
- a **build provenance attestation**: it proves that this repository's release workflow built
  the file.

Check the hash in PowerShell (the answer must be `True`):

```powershell
$f = "telcontar-<version>-windows-x64.msi"
(Get-FileHash $f -Algorithm SHA256).Hash -eq (Get-Content "$f.sha256").Split(" ")[0]
```

On Linux (`shasum -a 256 -c` on macOS):

```bash
sha256sum -c telcontar-<version>-py3-none-any.whl.sha256
```

Check the attestation with the [GitHub CLI](https://cli.github.com/):

```bash
gh attestation verify <file> --repo reboulip/telcontar
```

### Software bill of materials (SBOM)

Each release also carries CycloneDX SBOM files, each with its `.sha256` and its attestation:

| File | Lists |
|---|---|
| `telcontar-<version>-source.cdx.json` | the locked dependencies of the wheel and the sdist, with every extra |
| `telcontar-<version>-windows-<arch>.cdx.json` | the build environment of that Windows package (it also lists the build tools) |

---

## Update

**From the app:** Settings → **Version** → **Look for a new version**. With the MSI, one more click
downloads the new version, checks its SHA-256 and installs it: telcontar stops, then opens again in its
window. `tct update` does the same in a terminal.

The app looks for a new version each time it opens, and shows a button at the top when there is one. It
installs nothing until you click. It asks GitHub for the list of releases, and sends nothing about you.
To stop this, clear the box in the same place.

| You installed with | To update |
|---|---|
| the MSI | the app or `tct update`, or open the newer MSI yourself |
| uv | `tct daemon --stop`, then `uv tool upgrade telcontar` |
| the zip | unzip the newer one, and remove the old folder |
| the MCPB extension | install the newer `.mcpb` in Claude Desktop |

Your settings, your bases and the runtimes you connected stay. The skills in your runtimes follow the
new version, unless you edited them. An MSI update ends the telcontar servers that your AI apps keep
open: close those apps and open them again.

An older MSI does not install over a newer version. To go back, uninstall first; your data stays.

---

## Uninstall

Telcontar writes some things outside its install folder: entries in your AI runtimes' config
files, skills, the Windows right-click menu, keys in the OS keyring. Remove them first, then the
program.

```bash
tct uninstall --all
```

1. It stops the daemon.
2. It takes back what telcontar installed: the runtime entries and skills, what `tct setup`
   recorded, the right-click menu and the keyring entries of telcontar's providers. A config file
   you edited since keeps your edits; only the telcontar entry leaves it.
3. It asks whether to remove the data folder (settings, base indexes, downloaded models). The
   default is no. `--keep-data` or `--remove-data` answers in advance.

The data folder also stays without a terminal, with `--json`, or when a step failed (run the command
again). If you keep it, the providers stay in `config.toml` without their keys: enter a key again in
Settings after a new install.

Then remove the program:

- **MSI:** Settings → Apps → Telcontar → Uninstall. The MSI also runs
  `tct uninstall --all --keep-data` on its way out, and it keeps your data folder
  (`%LOCALAPPDATA%\telcontar`).
- **Zip:** delete its folder.
- **MCPB:** remove the extension in Claude Desktop's settings.
- **uv:** `uv tool uninstall telcontar`.

**Never removed** by any uninstall:

- your documents;
- each base's `.tct/` folder, with its trash (`.tct/bin/`) and its records. `tct uninstall --all`
  prints the path of each one: delete it by hand if you want that memory gone;
- the identity sheet `README.md` that a base wrote at its root;
- a machine policy that an administrator set ([Enterprise deployment](../user-guide/enterprise.md));
- the folder and keyring entry of telcontar 1.x.

To remove one runtime only: `tct uninstall <runtime>` (for example `tct uninstall opencode`). See
[Runtimes](../user-guide/runtimes.md).
