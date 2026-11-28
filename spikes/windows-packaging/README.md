# POC-7: Windows packaging

Report and maintainer procedure: `docs/developer/v2/poc/windows-packaging.md`.
CI: `.github/workflows/poc-windows-packaging.yml`. All of it runs on Windows only.

| File | Role |
|---|---|
| `AppxManifest.template.xml` | one template, rendered as variant A (default virtualization) and B (disabled) |
| `build_msix.ps1` | CI: layout, pack, self-signed certificate, sign; only the `.cer` is exported |
| `install_check.ps1` | CI and maintainer VM: trust, install, check, uninstall; writes JSON evidence |
| `verb_probe.py` | frozen into the package; writes an Explorer verb and config files from inside it |
| `mcpb/manifest.json` | MCPB `binary` server manifest |
| `mcpb_check.py` | MCP handshake from the unpacked `.mcpb` |
| `make_assets.py`, `assets/` | placeholder logos |

The scripts need no spike project: CI passes pinned versions to `uv run --no-project`.

`install_check.ps1` changes the current user's profile (test files under `%APPDATA%`,
`%LOCALAPPDATA%`, `%USERPROFILE%\.telcontar-poc`, two `HKCU` keys). Its `Cleanup` phase removes
them. Run it on a disposable VM.
