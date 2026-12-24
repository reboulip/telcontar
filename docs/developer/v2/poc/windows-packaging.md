# POC-7: Windows packaging and signing

!!! note "Code of this proof of concept"
    The `spikes/` folders this page names were deleted from `develop` (Phase 38, AM10). The code and
    the result files stay at the tag [`g0-spikes`](https://github.com/reboulip/telcontar/tree/g0-spikes).

!!! warning "Outcome: provisional (no Go or No-go yet)"
    CI run [46245791211](https://github.com/reboulip/telcontar/actions/runs/46245791211)
    (2026-11-29, commit `708b150`) passed. On an **elevated server** runner, both MSIX variants
    installed and uninstalled, and the MCPB handshake worked. Only variant B made the registry verb
    and all written files visible to other programs, and it leaves them behind at uninstall. The go
    criterion (install **without admin**) is **PENDING — maintainer (G0)**.

!!! danger "2026-11-29: builds stay unsigned"
    SignPath Foundation refused the application for now. Unsigned MSIX packages are for
    testing only, and one with executables needs admin rights
    ([Microsoft Learn](https://learn.microsoft.com/en-us/windows/msix/package/unsigned-package)).
    So **MSIX-first does not apply** to 2.0. The maintainer chose an **unsigned per-user MSI**,
    with the zip kept beside it. Neither an MSI nor an unsigned winget package was tested here. The MSIX
    results below stay useful for the backlog signing item, and the MSIX maintainer checks
    (steps 1 to 11) are optional until then. Step 12 (`.mcpb`) is still wanted at G0.

## Question

Can the existing PyInstaller build be delivered as an MSIX that a user installs without admin
rights, with `tct` on PATH, a per-user Explorer verb and a clean uninstall? Does the MCPB `binary`
server type accept the same build? Which package format does Phase 38 produce (ADR-20, Q-17)?

## Protocol as run, and deviations

Protocol, in `.github/workflows/poc-windows-packaging.yml` (spike code in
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
| Outcome | refused for now: the project is not yet adopted widely enough (2026-11-29) |

Windows builds therefore stay unsigned and signing is in the roadmap backlog (ADR-20, amended). The
Certum certificate that was the fallback is not bought for now. Details are in the
[deployment spec](../specs/integration-deployment.md).

## Environment and pinned versions

| Component | Version |
|---|---|
| CI runner | image `windows-2025-vs2026` 20261123.321.1; Windows Server 2025 Datacenter 24H2, build 26100; elevated `runneradmin` |
| Windows PowerShell | 5.1.26100.33822 |
| `makeappx`, `signtool` | Windows SDK 10.0.26100.0 |
| Python | 3.12 |
| PyInstaller | 6.22.3 (from `uv.lock`) |
| `mcp` (handshake client) | 1.28.0 (from `uv.lock`) |
| `@anthropic-ai/mcpb` | 2.1.2 (its own npm dependencies are not locked) |
| MCPB manifest version | 0.3 |
| MSIX version | `2.0.0.0` (from `2.0.0.dev0`) |

Not measured: a standard user, Windows 11 or 10 client editions, Explorer, Claude Desktop, ARM64,
Intune or App Installer deployment, upgrade between versions, antivirus, AppLocker or WDAC,
SmartScreen.

## Results against the go criteria

The go criterion for MSIX-first: step (2) of the spec works without admin. A PASS below covers only
what the row names; "runner" means the elevated server session.

| Criterion | Threshold | Measured | Verdict |
|---|---|---|---|
| Bundle wrapped into a signed MSIX in CI | both variants | A and B packed and signed, `CN=Telcontar POC Test` | PASS |
| Install and uninstall, runner (not the go criterion) | both variants | A and B: every phase `ok` (install 32 s and 19 s) | PASS |
| `tct` on PATH, runner | `tct --version` answers | `where.exe tct` finds the alias; prints `telcontar 2.0.0.dev0` (A and B) | PASS |
| Registry verb visible to other programs, runner, variant A | both keys visible | written and seen inside the package; absent outside | FAIL |
| Registry verb visible to other programs, runner, variant B | both keys visible | both keys visible outside | PASS |
| Written files visible to other programs, runner, variant A | all five | three of five (see below) | FAIL |
| Written files visible to other programs, runner, variant B | all five | five of five | PASS |
| Uninstall removes package, aliases, program files, package data, runner | all gone | all gone (A and B) | PASS |
| Install by a standard user | no elevation | MSI installed from a downloaded file on the maintainer's laptop (an administrator account, x64 MSI under ARM64 emulation): SmartScreen warning only, no administrator prompt. A non-administrator account was not tested on a client machine; the maintainer reports an equivalent install working in their company | PARTIAL (maintainer, G0 book R-02, 2026-12-02, WiX 5.0.2); risk accepted, the zip stays the fallback (D-10) |
| `tct` on PATH for a standard user | answers in a new terminal | `where.exe tct` finds `%LOCALAPPDATA%\Programs\Telcontar\tct.exe`; `tct --version` prints `telcontar 2.0.0.dev0`, but "a little slow" to answer (first-run scan only); 0.42 s on the next two calls (WiX 7 revalidation, 2026-12-05) | PASS for the administrator account (maintainer) |
| Registry verb in Explorer | shown and runs | — | PENDING — maintainer (G0) |
| Clean uninstall on a client VM | leftovers listed and accepted | MSI install, update to 2.0.1 and uninstall done on the maintainer's laptop; the output was not recorded | REPORTED DONE (maintainer, 2026-12-02, WiX 5.0.2); repeated with WiX 7.0.1 on 2026-12-05, identical |
| MCPB `binary` accepts the executable: validate, pack, unpack, handshake | all succeed | all succeeded; 45 tools, none of the required ones missing | PASS |
| MCPB installs in Claude Desktop | tools listed | installed, 45 tools listed, uninstall clean. The install path is awkward (Settings, Desktop app, Extensions, Advanced settings, Install extension): document it | PASS (maintainer, G0 book R-03, 2026-12-02) |
| SignPath application | date and outcome recorded | refused for now (reported by the maintainer, 2026-11-29); filing date not recorded | PASS (outcome recorded) |

### What other programs saw (runner)

"Visible" is what the unpackaged check script saw after the probe wrote from inside the package.

| Written by the package | A: visible | A: after uninstall | B: visible | B: after uninstall |
|---|---|---|---|---|
| Two `HKCU\Software\Classes` verbs | no (private hive) | gone | yes | **remain** |
| Change to an existing `%APPDATA%` file | yes | remains | yes | remains |
| New file in an existing `%APPDATA%` folder | yes | remains | yes | remains |
| New folder and file under `%APPDATA%` | no (private copy) | gone | yes | remains |
| New folder and file under `%LOCALAPPDATA%` | no (private copy) | gone | yes | remains |
| New folder and file under `%USERPROFILE%` | yes | remains | yes | remains |

The third row differs from a plain reading of Microsoft's description (new `AppData` files go to
the private location): here, a new file in a folder that already existed went to the real one.

### Sizes

| Item | Size |
|---|---|
| Package layout (bundle and probe) | 336.8 MB, 3319 files |
| `telcontar-poc-A.msix` / `-B.msix` | 177.8 MB each |
| `telcontar-poc.mcpb` | 145.5 MB packed, 259.6 MB unpacked, 3070 files |

## Maintainer checks

You need a disposable Windows 11 VM with an administrator account and a standard account.

### Get the test kit

The artifacts `poc7-msix` (348 MB) and `poc7-mcpb` (152 MB) of run 46245791211 are kept 14 days,
**until 2026-12-13**. Download them with a signed-in GitHub account, either from the run page
(section "Artifacts", then extract each zip) or with `gh`:

```powershell
gh run download 46245791211 -R reboulip/telcontar -n poc7-msix -D C:\poc
gh run download 46245791211 -R reboulip/telcontar -n poc7-mcpb -D C:\poc-mcpb
```

Both accounts must be able to read these folders. `install_check.ps1`, the `.cer` and the two
`.msix` files must be directly in `C:\poc`.

If the artifacts have expired, build new ones: open the run and choose "Re-run all jobs" (GitHub
allows this for 30 days after the run), or push a change under `spikes/windows-packaging/` to a
`feat/**` branch. The "Run workflow" button appears only once the workflow file is on the default
branch. Each run makes a new certificate, so use the `.cer` and `.msix` of the same download. A
re-run has not been tried.

### Steps

Open Windows PowerShell. Each phase writes a JSON file to
`%USERPROFILE%\telcontar-poc-results\`; keep these files. In the commands below, `ic` means:

```powershell
powershell -ExecutionPolicy Bypass -File C:\poc\install_check.ps1
```

| # | Account | How | Check | Status |
|---|---|---|---|---|
| 1 | admin, elevated | `ic -Phase TrustCert` | the certificate is imported into `LocalMachine\TrustedPeople` | PENDING — maintainer (G0) |
| 2 | standard | `ic -Phase Cleanup`, then `ic -Phase Prepare` | `%APPDATA%\TelcontarPocCfg\existing.json` exists before install | PENDING — maintainer (G0) |
| 3 | standard | `ic -Phase Install -Variant A` | succeeds with no elevation prompt; `session.elevated` is `false` | PENDING — maintainer (G0) |
| 4 | standard, new terminal | `where.exe tct`, `tct --version` | the alias resolves and prints a version | PENDING — maintainer (G0) |
| 5 | standard | `ic -Phase Check -Variant A` | compare `outside_view` with the runner table above | PENDING — maintainer (G0) |
| 6 | standard | Explorer: right-click a folder, then a folder background ("Show more options") | is "Telcontar POC" there (not expected for A); a click appends to `%USERPROFILE%\telcontar-poc-clicked.txt` | PENDING — maintainer (G0) |
| 7 | standard | in an MCP client, add a stdio server with command `tct` and argument `--mcp-server` | the server starts and its tools are listed (stdio through the alias) | PENDING — maintainer (G0) |
| 8 | standard | `ic -Phase Uninstall -Variant A` (or Settings > Apps) | alias and program files gone; note what is left in `outside_view` and `private_store` | PENDING — maintainer (G0) |
| 9 | standard | `ic -Phase Cleanup -Variant B`, `ic -Phase Prepare -Variant B`, then steps 3 to 8 with variant B | same checks; install without elevation; after uninstall, does the leftover verb still show in Explorer | PENDING — maintainer (G0) |
| 10 | standard | `ic -Phase Cleanup` | test files and keys are removed | PENDING — maintainer (G0) |
| 11 | admin, elevated | `ic -Phase UntrustCert` | the test certificate is removed | PENDING — maintainer (G0) |
| 12 | standard | open `C:\poc-mcpb\telcontar-poc.mcpb` with Claude Desktop, install, then remove it | install succeeds, the server starts, its tools are listed | PASS (maintainer, 2026-12-02): 45 tools |
| 13 | — | SignPath Foundation mail | record the application date and the outcome above | outcome recorded: refused (2026-11-29); filing date not recorded |

Run one variant at a time: both declare the alias `tct.exe`.

## Unsigned per-user MSI (follow-up, 2026-11-30)

Run [46390979371](https://github.com/reboulip/telcontar/actions/runs/46390979371), job `msi` of the same workflow, Windows Server 2025 runner. The MSI is built with
WiX 5.0.2 (MS-RL, no maintenance-fee EULA) from `spikes/windows-packaging/msi/telcontar.wxs`.
It installs to `%LOCALAPPDATA%\Programs\Telcontar`, adds that folder to the user `PATH`, adds a
Start menu shortcut, and makes `tct.exe` as a copy of the console executable at install time.

| Measure or check | Result |
|---|---|
| Size | 132.3 MB (the zip of the same build: 157.8 MB); 336 MB installed, 3,259 files |
| Longest installed path | 164 characters (runner profile) |
| Install, upgrade, uninstall | about 14, 25 and 13 s, all exit 0 |
| Package declares that it needs no elevation | yes |
| `tct --version` from the new user `PATH`; MCP handshake from the installed program | pass |
| Upgrade 2.0.0 to 2.0.1 | one entry, one `PATH` entry |
| Uninstall | no file, folder, shortcut, `PATH` entry or entry left |
| Standard account, machine as it is | **refused**, 1625 "forbidden by system policy" |
| Same account, policy `DisableMSI` set to 0 | installed, exit 0, no elevation |

The runner has no `DisableMSI` value in the registry, yet Windows Installer reports
`DisableMsi is 1`: unmanaged installs by non-administrators are blocked
([DisableMSI](https://learn.microsoft.com/en-us/windows/win32/msi/disablemsi)). So the package is
sound and the machine policy decides. A Windows 11 client and a managed PC are **not tested**:
where the policy is 1 or 2, a standard user cannot install any unsigned per-user MSI and needs the
zip, or a deployment by IT.

## Decision logic (package format)

| Observation at G0 | Decision |
|---|---|
| A standard user installs a variant, `tct` is on PATH, the verb and config files reach other programs, uninstall is clean | MSIX-first for Phase 38, with that variant |
| Only variant B makes the verb and files visible | MSIX-first with variant B; record that Windows leaves those writes at uninstall, and require "Remove integrations" first |
| Standard-user install works but neither variant makes the verb or files usable | decide at G0: MSI (WiX), or MSIX plus integrations written by an unpackaged step |
| A standard user cannot install either variant | MSI (WiX) for Phase 38; keep the zip |
| `.mcpb` fails in CI or in Claude Desktop | keep MSIX or MSI decision; amend the MCPB item of Phase 38 |

The runner results match the second row (variant B). This holds only if a standard user can install
variant B, which is not tested yet.

## Gaps and workarounds

- Variant B leaves the verbs after uninstall, while the alias they call is removed: Explorer would
  keep a dead entry. Workaround: run "Remove integrations" before uninstall, as the deployment spec
  already asks, because MSIX cannot run code at uninstall.
- Variant A cannot add the Explorer verb from the packaged process.
- Variant A: a data folder that the package creates under `%LOCALAPPDATA%` is private and removed at
  uninstall (inferred from the probe's test folder). That conflicts with the spec's "default keep"
  for indexes and models, and an unpackaged `tct` would not see the folder.
- `mcpb pack` dropped 189 bundle files by its default patterns (178 `*.map`, 11
  `package-lock.json`, all under `nicegui`). The MCP handshake still worked; the web UI was not
  started from the unpacked bundle.
- The POC copies the build steps of `windows-build.yml`; keep both in step until Phase 38.
- GitHub warns that some actions used here target Node.js 20, which is deprecated.

## Unverified assumptions

- A package that declares `unvirtualizedResources` can be sideloaded by a standard user. On the
  elevated runner it installed without Store approval.
- Explorer reads the verbs that variant B writes. They are visible in the registry; Explorer itself
  was not tested.
- The execution alias passes standard **input** through, which a stdio MCP server needs. Output
  through the aliases was captured; no MCP session was run through `tct`.
- A Windows 11 client behaves like the Server 2025 runner for virtualization.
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

ADR-20 was amended on 2026-11-29 (signing deferred). Text to add after the maintainer checks:

> **Phase 0 outcome (POC-7, [date]):** Windows package format: unsigned per-user MSI (WiX),
> zip kept; not tested in Phase 28. The MCPB `binary` server type accepts the PyInstaller build in CI;
> Claude Desktop [accepts / does not accept] it. MSIX waits for code signing.

### WiX 7.0.1 revalidation (2026-12-05)

Decision D-09 moves the build to WiX 7.0.1 (the tool is MS-RL; its maintenance-fee EULA `wix7` is
accepted in the workflow with `-acceptEula wix7`, for a personal open-source project below the
organisation threshold). `telcontar.wxs` uses no WiX extension, so the MSI holds no WiX code.
Run [47568287356](https://github.com/reboulip/telcontar/actions/runs/47568287356) (branch
`feat/msi-wix7`): the 15 checks of `msi_check.ps1` pass as with 5.0.2 (install 18 s, upgrade to
2.0.1 keeps one entry and `PATH` once, uninstall leaves nothing, `tct` handshake with 45 tools);
the MSI is 132.5 MB, built in 74 to 80 s. A non-administrator account is still refused with code
1625 on the runner and installs with `DisableMSI=0`. The maintainer repeated the install, update
and uninstall on the laptop with these MSIs (G0 book R-02, steps 9 to 14, 2026-12-05): everything
behaves as with 5.0.2, still with the SmartScreen warning and no administrator prompt. `tct --version`
is slow on the first call only (Defender's first-run scan) and takes 0.42 s afterwards, under the 1.5 s startup budget.

## Items to amend (Phases 29–38)

Proposed, to confirm at G0:

- Backlog signing item (MSIX): declare `unvirtualizedResources` and disable write
  virtualization (or test the Windows 11 per-key exclusions first).
- Phase 38, uninstall: the settings screen and the user docs must require "Remove integrations"
  before removing the package.
- Phase 38, MCPB: decide whether to leave the windowed executable and the web UI files out of the
  extension to reduce its size.

**Added 2026-11-30.** AM3: keep the zip beside the MSI and document the Windows Installer policy
refusal (1625); choose the WiX version (5.0.2 needs no EULA). **Decided at G0 (D-09): WiX 7.0.1**, see the follow-up below.

## Reproduce

Evidence: run 46245791211, artifacts `poc7-install-results` (one JSON file per phase and variant)
and `poc7-mcpb` (`validate.log`, `pack.log`, `mcpb-check.json`); sizes and checksums of the MSIX
files are in the build log and in `build-info.json` of `poc7-msix`. To run again, see "Get the test
kit".
