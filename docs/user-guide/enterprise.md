# Enterprise Deployment

This page is for administrators. It covers the **machine policy** (rules a user cannot relax), a
silent setup, and the checks you can run on a download.

The machine policy is not the approval [policy](approval-policy.md#the-policy) of a base: that
one is the user's own, per taxonomy.

## The machine policy

A machine policy imposes settings on every user of a computer. Telcontar applies it wherever it
reads the user's `config.toml`, so the approval mode, the egress checks and the routing all see
the effective values. A running daemon follows a change of the policy without a restart.

Precedence: **machine policy > user settings > base settings**. A user or a base can still be
stricter.

### Where it lives

| OS | File |
|---|---|
| Windows | `<ProgramData>\telcontar\policy.toml` (usually `C:\ProgramData\telcontar\policy.toml`) |
| Linux | `/etc/telcontar/policy.toml` |
| macOS | `/Library/Application Support/telcontar/policy.toml` |

On Windows, telcontar also reads the values of the registry key
`HKLM\Software\Policies\telcontar`, for deployment by Group Policy or Intune. For each setting,
the registry value beats the file.

No environment variable moves either source; `TCT_HOME` does not either.

### Who may write it

- **Windows:** the file counts only when its owner, and the owner of its folder, is SYSTEM or
  BUILTIN\Administrators. A file created from a normal (not elevated) prompt is owned by the user
  and is ignored: create the folder and the file from an elevated prompt. The registry key under
  HKLM is trusted as it is.
- **Linux and macOS:** the file counts only when root owns it and its folder, and neither group nor
  others can write them.

An ignored file is logged and never stops telcontar. So a user can neither impose a policy nor
break one.

### Format

The file takes the keys of `config.toml`, plus `schema = 1` and an `[allow]` table:

```toml
schema = 1

[approval]
mode = "destructive_only"

[egress]
mode = "local_only"
local_runtimes = ["mcp:corp-agent"]

[sensitivity]
default = "mask"
labels = { "Highly Confidential" = "block" }

[models]
mirror = "https://artifacts.example.com/hf"

[allow]
provider_hosts = ["api.mistral.ai"]
models = ["mistral-5-nano"]
profiles = ["generic", "is_it_project"]
local_inference = true
updates = false               # your organisation deploys the new versions
```

In the registry, each value name is the dotted key, in any letter case: `approval.mode`,
`egress.mode`, `allow.provider_hosts`, `sensitivity.labels.<label name>`. Value types:

| Registry type | Read as |
|---|---|
| `REG_SZ`, `REG_EXPAND_SZ` (not expanded) | a string |
| `REG_DWORD` 0 or 1 | a boolean |
| `REG_MULTI_SZ` | a list |

Any other type fails closed (below). The key has no subkeys.

### What a setting does

| Kind | Settings | Effect |
|---|---|---|
| **Floor** | `approval.mode` (`never` < `policy` < `destructive_only` < `always`), `egress.mode` (`allowed` < `local_only`), `sensitivity.*` (`allow` < `mask` < `block`) | The stricter of the machine's and the user's value wins. |
| **Pin** | `egress.local_runtimes`, `routing.<task>`, `models.mirror` | The machine's value replaces the user's. |
| **Allowlist** | `allow.provider_hosts` (a host, or `*.domain`), `allow.models` (exact model names for the built-in runtime's provider), `allow.profiles` (built-in profile ids), `allow.local_inference` (default `true`) | Anything outside the list is refused. A base whose profile is outside `allow.profiles` does not open. |

Notes:

- Any machine `sensitivity` key other than `enabled = false` turns sensitivity on.
- Each personal-data class and each label is floored at the machine's value for it, else the
  machine's `default`. Label names match without regard to letter case.
- `allow.updates = false`: telcontar never looks for a new version, in the app or with `tct update`.
- `allow.local_inference = false` routes every task to the runtime (it beats a routing pin) and
  refuses every model download.

### What the user sees

- The app's **Settings** screen shows each imposed value as **locked**, and names the sources in
  force. The approval mode reads "set by your organisation".
- A change that the policy forbids is refused before anything is written, with the error
  `policy_locked` (exit code 3 on the command line). The message names the setting and its source.
  This covers:
    - settings;
    - providers and models outside the allowlists: when set, during setup, and at use;
    - a profile outside the allowlist: when a base is created, or when a base's own profile extends
      one;
    - model downloads when local inference is off.
- A floor shows up as the usual refusals: a plan that waits for approval (`approval_required`),
  text refused to a runtime (`egress_blocked`).

### Fail closed

A policy source that telcontar trusts but cannot use stops every command that reads the
configuration, with `config_invalid`. The message names the source and tells the user to ask the
administrator. The causes:

- a file that cannot be read or is not valid TOML;
- an unknown key, a value of the wrong type, or a newer `schema`;
- a registry value of another type.

### Known limits

- On Windows, only the owner of the file and of its folder is checked, not the access list.
- `allow.local_inference = false` together with a sensitivity rule `mask` or `block` for `person`
  refuses every document to non-local runtimes (`pii_unchecked`): no local model finds the person
  names.
- `tct uninstall --all` never touches the machine policy, nor anything under HKLM or ProgramData.

!!! note "Validation status"
    The registry source and the owner check are tested on GitHub's Windows runners, with the
    registry values under a test key. Checked by hand in December 2026: a file written without
    administrator rights is ignored (two Windows 11 PCs), and one written with them, or the registry
    key, locks the setting (one PC).

## Silent setup

`tct setup --answers setup.toml` runs the [setup wizard](../getting-started/quickstart.md) with no
question: the file is the user's agreement, and the changes it lists are made.

```toml
language = "fr"
runtimes = ["claude-code", "vscode"]
explorer = true                  # the right-click menu of folders (Windows only)
models = ["gliner25-multi-int4"]
base = "D:\\Projects\\SIRH"
profile = "is_it_project"
check = true

[provider]
id = "corp"
base_url = "https://api.mistral.ai/v1"
model = "mistral-5-nano"
# api_version = "2024-10-21"     # Azure OpenAI only
key_env = "TCT_PROVIDER_KEY"     # the environment variable that holds the key
```

- The file never holds a key: a `key` field is refused, and so is a `key_env` variable that is
  not set. The key goes to the user's OS keyring.
- Unknown fields are refused. Every field is optional.
- `explorer = true` is refused off Windows (`not_supported`), before any change. `tct uninstall explorer`
  removes the menu.
- **From telcontar 1.x.** With no `[provider]` in the file and none in telcontar 2, the setup takes over
  the endpoint, the model and the key that 1.x used, if the machine policy allows them. A `base` that 1.x
  organised is migrated. The list of changes says both. The 1.x settings stay as they are.
- The same file run twice changes nothing the second time.
- `tct setup --answers setup.toml --dry-run` lists the changes and makes none.
- `tct uninstall setup` takes back what the wizard recorded (config keys, keyring entries,
  downloaded models). A base it created stays.

## Packages

- The Windows MSI is **per user** and needs no administrator rights. There is no per-machine
  package in 2.0. Where Windows Installer policy lets only administrators install MSI packages
  (error 1625), deploy the MSI with your tools, or approve the zip.
- Defender's **controlled folder access**, when your organisation turns it on, stops telcontar from writing in
  Documents, Desktop and Pictures, because it does not know the program. A user without administrator rights
  cannot allow it: add `%LOCALAPPDATA%\Programs\Telcontar\tct.exe` to the allowed applications for them (Intune,
  Group Policy, or `Add-MpPreference -ControlledFolderAccessAllowedApplications`).
- The files are not code-signed. An application-control policy that blocks unsigned programs
  blocks them.
- Each file has a `.sha256`, a build provenance attestation and an SBOM
  ([Verify a download](../getting-started/installation.md#verify-a-download)).
- CI checks the locked dependencies with `pip-audit` on every change. Accepted advisories are
  listed, each with a reason and a review date, in `.github/pip-audit-exceptions.txt`.
