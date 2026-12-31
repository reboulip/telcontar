**2.4 is a beta.** It is complete, and a small group of people is trying it on real folders. Keep a copy of the
documents that matter, and [tell us](https://github.com/reboulip/telcontar/issues/new/choose) what goes wrong.

## Before you update from 2.3

- **Reviewing a set of duplicates or versions now moves its files at once**: copies go to the trash, old versions to the archive, and Undo brings them back. Sets you reviewed before the update do not move by themselves.
- **The sheet of a base (its `README.md`) has new parts.** Once 2.4 has written it, telcontar 2.3 can no longer read that base. Update every PC that opens the same folder.

## Before you update from 2.0

The first time 2.1 or later opens a base, it updates telcontar's index of that base on your PC. After that, telcontar 2.0
refuses to open the base. To go back to 2.0, stop telcontar (`tct daemon --stop`) and move the file `state.db` of the
base out of `%LOCALAPPDATA%\telcontar\kbs\<base id>` (Linux: `~/.local/share/telcontar/kbs/<base id>`): 2.0 builds it
again. Your documents and the records of the base do not change.

## What is new in 2.4

- **Search:** the first scan now reads the text of every document that has some, without a model. A word also finds its other common endings in English, French and German, and each result shows the passage. The first scan with 2.4 takes longer for this, also in a base you already have; it goes on in the background.
- **Reviews:** each set opens in its own page. Validating it moves the files at once, with Undo. If you chose to approve everything, the plan still waits for you.
- **Sheet of the base:** `README.md` now says how to use the folder: what it is for, where to find what, which documents decide. You accept each part, or say what to write again.
- **Documents to read yourself:** a page lists those telcontar could not read well. You open the file and type its title, date and type.
- **Trash:** the dashboard tells you when files have been there for more than 60 days, and can delete them after a question. Nothing is deleted without you, and the app never deletes what has been there for less than 30 days.
- **The app stays open:** its session no longer ends while the window is open.
- **Rate limits:** when your AI service limits the requests, telcontar waits and goes on instead of failing.
- **Health check:** the dashboard says what is new in a base when you open it.
- **Settings:** change or remove an AI service, and read the errors to copy them into a report. Nothing is sent for you.
- **Browse the graph (trial):** from the dashboard, go from a person or a concept to what is linked to it. Tell us if it is useful.
- **A new logo,** and commands that start faster.

**To read scans, download the model first** (13 MB, PP-OCRv5, Chinese origin): `tct models pull ppocrv5-latin`, or the setup in the app. Without it, scans have no text, as before. A page on its side, columns side by side and handwriting are read badly.

**Python 3.14 or later** is now needed to install from PyPI. `uv tool install telcontar` gets it for you, and the Windows
files below contain it.

## Windows downloads

Each Windows file exists for **x64** and **ARM64**: take the one that matches your PC
(Settings → System → About → System type). Without these files, install from PyPI:
`uv tool install telcontar` (on ARM64 this builds one dependency and needs a Rust toolchain). If no
Windows file is attached below, the Windows build failed for this release.

| File | What it is |
|---|---|
| `telcontar-<version>-windows-<arch>.msi` | Installer for your user only, no administrator rights. Adds `tct` to your PATH and a Start menu entry. Remove it in Settings → Apps. |
| `telcontar-<version>-windows-<arch>.zip` | The same program, no installer: unzip it anywhere and run `tct.exe`. |
| `telcontar-<version>-windows-<arch>.mcpb` | Extension for Claude Desktop: Settings → Extensions → Advanced settings → Install extension, then pick the file. |

**The files are not code-signed.** Windows SmartScreen can show "Windows protected your PC" when
you open one: choose **More info**, then **Run anyway**. On a managed PC, an application-control
policy can block unsigned programs: ask your IT team.

**"This installation is forbidden by system policy" (error 1625).** Some PCs (most managed ones)
let only administrators install MSI packages. On a work PC, ask your IT team to deploy the MSI or to
approve the zip. On a PC of your own, use the zip.

**The first start is slow.** Microsoft Defender scans the program the first time it runs; later
starts are fast.

**Check a download** before you open it. The hash must match the `.sha256` file next to it, and
the attestation proves that this repository's release workflow built the file:

```powershell
(Get-FileHash telcontar-<version>-windows-x64.msi -Algorithm SHA256).Hash   # compare with the .sha256 file
gh attestation verify telcontar-<version>-windows-x64.msi --repo reboulip/telcontar
```
