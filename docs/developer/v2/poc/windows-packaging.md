# POC-7: Windows packaging and signing

!!! warning "Outcome: not decided yet (provisional)"
    No Windows check has run. The CI results are pending, and the install checks are
    **PENDING — maintainer (G0)**. This page makes no Go or No-go claim.

## Question

Can the existing PyInstaller build be delivered as an MSIX that a user installs without admin
rights, with `tct` on PATH, a per-user Explorer verb and a clean uninstall? Does the MCPB `binary`
server type accept the same build? Which package format does Phase 38 produce (ADR-20, Q-17)?

## Protocol as run, and deviations

Planned protocol, in `.github/workflows/poc-windows-packaging.yml` (spike code in
`spikes/windows-packaging/`):

1. `bundle`: the build steps of `windows-build.yml`, copied without the provenance
   attestation, so the proof publishes nothing and needs no write permission.
2. `msix`: lay out the bundle plus a frozen probe, pack two variants with `makeappx`, sign them
   with a throwaway self-signed certificate (`signtool`), upload them with the public `.cer`.
   Then try to install, check and uninstall each one on the runner (best effort).
3. `mcpb`: validate and pack a `binary` server manifest, unpack it, and run an MCP handshake with
   the unpacked executable.

| Variant | Package name | Manifest |
|---|---|---|
| A | `TelcontarPoc.A` | default MSIX virtualization |
| B | `TelcontarPoc.B` | `desktop6` registry and file system write virtualization disabled, restricted capability `unvirtualizedResources` |

Deviations from the [spec](../specs/poc-plan.md):

- The test certificate is self-signed, so an administrator must trust it once on the VM. The
  install itself is then done by a standard user. A certificate that chains to a public root
  should need no such step; this POC does not test that.
- The packaged build is the 1.x bundle. `tct` is an execution alias for `telcontar-cli.exe`, so
  `tct --version` prints `telcontar <version>`, not the 2.x output.
- A probe executable stands in for `tct install explorer` and `tct install <runtime>`.
- The CI install step is the only step allowed to fail. Its outcome goes to
  `install-step-outcome.txt` in the artifact `poc7-install-results`, to the job summary and to a
  warning.

### SignPath Foundation application

| Item | Value |
|---|---|
| Application | filed by the maintainer |
| Application date | not recorded |
| Outcome | pending (waiting for SignPath Foundation) |

On refusal, the fallback is a Certum Open Source certificate (about €69 the first year, then about
€29), as in the [deployment spec](../specs/integration-deployment.md).

## Environment and pinned versions

| Component | Version |
|---|---|
| CI runner | `windows-latest` (elevated, server image); exact build: pending CI run |
| Python | 3.12 |
| PyInstaller | 6.22.3 (from `uv.lock`) |
| `mcp` (handshake client) | 1.28.0 (from `uv.lock`) |
| `@anthropic-ai/mcpb` | 2.1.2 (its own npm dependencies are not locked) |
| MCPB manifest version | 0.3 |
| `makeappx`, `signtool` | newest Windows SDK on the runner: pending CI run |
| MSIX version | `2.0.0.0` (from `2.0.0.dev0`) |

Checked on Linux only: the workflow passes `actionlint`; both rendered manifests are well-formed
XML (not checked against the MSIX schema); `mcpb` 2.1.2 validates, packs and unpacks the manifest
with a stand-in file instead of the executable. The PowerShell scripts have not run or been parsed.

Not measured: Windows 10, ARM64, Intune or App Installer deployment, upgrade between versions,
antivirus, AppLocker or WDAC, SmartScreen.

## Results against the go criteria

The go criterion for MSIX-first: step (2) of the spec works without admin.

| Criterion | Threshold | Measured | Verdict |
|---|---|---|---|
| Bundle wrapped into a signed MSIX in CI | both variants | pending CI run | NOT MEASURED — pending CI run |
| Install and uninstall on the elevated runner (best effort, not the go criterion) | both variants | pending CI run | NOT MEASURED — pending CI run |
| Install by a standard user | no elevation | — | PENDING — maintainer (G0) |
| `tct` on PATH | `tct --version` answers in a new terminal | — | PENDING — maintainer (G0) |
| Per-user registry verb added from the package | visible and usable in Explorer | — | PENDING — maintainer (G0) |
| Config files written from the package | visible to other programs | — | PENDING — maintainer (G0) |
| Clean uninstall | package, alias and program files gone; leftovers listed | — | PENDING — maintainer (G0) |
| MCPB `binary` accepts the executable: validate, pack, handshake | all succeed | pending CI run | NOT MEASURED — pending CI run |
| MCPB installs in Claude Desktop | tools listed | — | PENDING — maintainer (G0) |
| SignPath application | date and outcome recorded | filed, outcome pending, date not recorded | PENDING — maintainer (G0) |

## Maintainer checks

You need a disposable Windows 11 VM with an administrator account and a standard account.

Download the artifacts `poc7-msix` and `poc7-mcpb` from the workflow run (kept 14 days). Put their
content in a folder that both accounts can read, for example `C:\poc`. Open Windows PowerShell
there. Each phase writes a JSON file to `%USERPROFILE%\telcontar-poc-results\`; keep these files.
In the commands below, `ic` means:

```powershell
powershell -ExecutionPolicy Bypass -File C:\poc\install_check.ps1
```

| # | Account | How | Check | Status |
|---|---|---|---|---|
| 1 | admin, elevated | `ic -Phase TrustCert` | the certificate is imported into `LocalMachine\TrustedPeople` | PENDING — maintainer (G0) |
| 2 | standard | `ic -Phase Cleanup`, then `ic -Phase Prepare` | `%APPDATA%\TelcontarPocCfg\existing.json` exists before install | PENDING — maintainer (G0) |
| 3 | standard | `ic -Phase Install -Variant A` | succeeds with no elevation prompt; `session.elevated` is `false` | PENDING — maintainer (G0) |
| 4 | standard, new terminal | `where.exe tct`, `tct --version` | the alias resolves and prints a version | PENDING — maintainer (G0) |
| 5 | standard | `ic -Phase Check -Variant A` | read `outside_view`: which registry keys and files exist for other programs | PENDING — maintainer (G0) |
| 6 | standard | Explorer: right-click a folder, then a folder background ("Show more options") | is "Telcontar POC" there; a click appends to `%USERPROFILE%\telcontar-poc-clicked.txt` | PENDING — maintainer (G0) |
| 7 | standard | `ic -Phase Uninstall -Variant A` (or Settings > Apps) | alias and program files gone; note what is left in `outside_view` and `private_store` | PENDING — maintainer (G0) |
| 8 | standard | `ic -Phase Cleanup`, `ic -Phase Prepare`, then steps 3 to 7 with `-Variant B` | same checks; also whether variant B installs without elevation | PENDING — maintainer (G0) |
| 9 | standard | `ic -Phase Cleanup` | test files and keys are removed | PENDING — maintainer (G0) |
| 10 | admin, elevated | `ic -Phase UntrustCert` | the test certificate is removed | PENDING — maintainer (G0) |
| 11 | standard | open `telcontar-poc.mcpb` with Claude Desktop, install, then remove it | install succeeds, the server starts, its tools are listed | PENDING — maintainer (G0) |
| 12 | — | SignPath Foundation mail | record the application date and the outcome above | PENDING — maintainer (G0) |

Run one variant at a time: both declare the alias `tct.exe`.

## Decision logic (package format)

| Observation at G0 | Decision |
|---|---|
| A standard user installs a variant, `tct` is on PATH, the verb and config files reach other programs, uninstall is clean | MSIX-first for Phase 38, with that variant |
| Only variant B makes the verb and files visible | MSIX-first with variant B; record that Windows leaves those writes at uninstall, and require "Remove integrations" first |
| Standard-user install works but neither variant makes the verb or files usable | decide at G0: MSI (WiX), or MSIX plus integrations written by an unpackaged step |
| A standard user cannot install either variant | MSI (WiX) for Phase 38; keep the zip |
| `.mcpb` fails in CI or in Claude Desktop | keep MSIX or MSI decision; amend the MCPB item of Phase 38 |

## Gaps and workarounds

- The POC copies the build steps of `windows-build.yml`; keep both in step until Phase 38.
- MSIX cannot run code at uninstall. Files and keys written outside the package stay; the
  deployment spec already asks the user to run "Remove integrations" first.
- `mcpb pack` has default exclude patterns (for example `*.log`, `*.map`, `.env*`). The handshake
  check lists every bundle file that the pack dropped (`dropped_by_pack`).

## Unverified assumptions

- A package that declares `unvirtualizedResources` can be sideloaded without admin rights and
  without Store approval.
- `HKCU\Software\Classes` verbs written with virtualization disabled are read by Explorer.
- The `uap3` / `desktop` execution alias form passes console input and output through, which a
  stdio MCP server needs. The CI check only captures `tct --version`.
- Sideloading is enabled by default on the target machines; enterprise policy can turn it off.
- The SignPath certificate subject can be used as the MSIX `Publisher`.
- Claude Desktop accepts a `binary` bundle of this size. The CI handshake only imitates a host.
- Windows 11 also offers per-key exclusions (`virtualization:ExcludedKeys`); not tested here.

Sources: Microsoft Learn,
[Flexible virtualization](https://learn.microsoft.com/en-us/windows/msix/desktop/flexible-virtualization),
[packaging extensions](https://learn.microsoft.com/en-us/windows/apps/desktop/modernize/desktop-to-uwp-extensions),
[signing certificate](https://learn.microsoft.com/en-us/windows/msix/package/create-certificate-package-signing);
[MCPB manifest](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md).

## Proposed ADR update

To apply to ADR-20 once the checks are done (not before). Proposed text, with the open choices in
brackets:

> **Phase 0 outcome (POC-7, [date]):** Windows package format: [MSIX first, variant A | B / MSI
> (WiX)]. A standard user [can / cannot] install the test MSIX. The MCPB `binary` server type
> [accepts / does not accept] the PyInstaller build. SignPath Foundation: application filed,
> outcome [pending / accepted / refused → Certum Open Source].

## Items to amend (Phases 29–38)

None yet. If the result is MSI, or MSIX variant B, amend the Phase 38 packaging and uninstall
items accordingly.

## Reproduce

Run the workflow "POC-7 Windows packaging" (Actions, or a push to a `feat/**` branch that touches
`spikes/windows-packaging/` or the workflow file), then follow "Maintainer checks".
