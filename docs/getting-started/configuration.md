# Configuration

Most people never edit a file: `tct setup` and the **Settings** screen of the app (`tct app`) set
what matters. This page says where the settings live and what each one does.

There are three levels. A stricter level always wins on safety settings:

1. the **machine policy** that an administrator sets ([Enterprise deployment](../user-guide/enterprise.md));
2. your **user settings**, `config.toml` in the data folder;
3. the **base settings**, `.tct/kb.toml` in each base. They travel with the folder, so they can
   only make a setting stricter, never looser.

## The data folder

Telcontar keeps its own files in one data folder, outside your documents:

| OS | Default data folder |
|---|---|
| Windows | `%LOCALAPPDATA%\telcontar` |
| Linux | `~/.local/share/telcontar` |
| macOS | `~/Library/Application Support/telcontar` |

| Inside | What |
|---|---|
| `config.toml` | your settings |
| `kbs/<base id>/` | for each base: the local index, the knowledge graph, the text cache, the egress log, the proof that you approved a policy, and the calibration. `tct rebuild --all` rebuilds the index and the graph from the base |
| `models/` | local model weights (`tct models pull`) |
| `daemon/` | the daemon's lock, pid and logs (telcontar writes no document name, folder or content in them) |
| `updates/` | the last update the app or `tct update` downloaded, and its log |
| `install/` | the install manifest and the backups of the config files `tct install` changed |

**`TCT_HOME`.** Set this environment variable to use another data folder. Each data folder has its
own daemon, so two values give two independent setups. It does not move the machine policy.

## `config.toml`

- With no file, the defaults apply. Reading never creates the file.
- A running daemon reads the file again when it changes, except the `[daemon]` keys, read at its
  start.
- A file that is not valid TOML stops every command with `config_invalid`.
- The model key is never in this file: it is in the OS keyring.

```toml
language = "en"                  # en, fr or de: the app, the prompts and the outputs

[approval]
mode = "policy"                  # always | destructive_only | policy | never

[egress]
mode = "allowed"                 # allowed | local_only
local_runtimes = []              # MCP clients you declare local, e.g. ["mcp:my-local-agent"]

[sensitivity]
enabled = false                  # off by default
default = "allow"                # allow | mask | block
labels = {}                      # Microsoft Purview label name → action
pii = {}                         # email, phone, iban, person → action

[routing]                        # where each task runs: local (on this CPU) or runtime (a model)
entities = "local"
pii = "local"
ocr = "local"                    # the text of scanned pages; runtime: scans are not read
pair_presort = "local"
prequalify = "runtime"
classify = "runtime"
summarise = "runtime"
extract_ku = "runtime"

[models]
# mirror = "https://mirror.example.com/hf"   # an internal mirror for model downloads (unset: Hugging Face)

[updates]
check = true                     # look for a new version each time the app opens

[graph]
engine = "relate"                # relate (default) | ladybug (needs the ladybug extra)

[runtime]
provider = "default"             # the provider the built-in runtime uses
parallel = 4                     # documents a headless run reads at once, 1 to 8; 1 for a local
                                 # model or a strict rate limit (file only, no screen)

[providers.default]
base_url = "https://api.mistral.ai/v1"
model = "mistral-5-nano"
api = "chat_completions"         # chat_completions | responses
# api_version = "2024-10-21"     # Azure OpenAI only
price_input_per_m = 0.105        # your price per million tokens, for cost estimates: check it
price_output_per_m = 0.30        # on your provider's page

[daemon]
idle_timeout = 900               # seconds with no client and no job before the daemon stops
watch = true                     # rescan a base when its files change
watch_debounce = 2.0             # longest time to group changes, in seconds; half a second of quiet ends a batch
```

You change the approval mode in the app's Settings or in this file: no environment variable and no tool
argument changes it, and no AI model can. See [Approval and policy](../user-guide/approval-policy.md).

## Settings in the app

The **Settings** screen of `tct app` edits:

- the language of the app, and the language a base is pinned to;
- the approval mode;
- the routing of each task, the egress mode and the list of local runtimes;
- the model providers: add, edit or remove one, store its key, choose the one in use, check that it answers;
- the base's profile (a form, see [Domain profiles](../user-guide/profiles.md)).

A setting that the machine
policy imposes is shown as locked. The screen also opens the setup wizard again.

**Errors.** **Settings**, **Errors** (**See the errors**) shows the errors of the log. **Copy** them, then
**Open the report form**: the form on GitHub is public, so read the text before you paste it. Nothing is
sent from the app. The page gives the path of the full log, as `tct daemon --status` does.

## Model providers and keys

The built-in runtime (the app's conversations, `tct analyze --run`, `tct ventilate --llm`) needs one
OpenAI-compatible endpoint. You do not need one to use telcontar from Claude Code, VS Code or
another runtime: those use their own model.

- A provider is a `[providers.<id>]` table. Its `base_url` must use `https`, or `http` to this
  machine only (`localhost`, `127.0.0.1`, `::1`), so a key never crosses a network in clear text.
- Azure OpenAI: set `api_version`.
- The key lives in the OS keyring (Windows Credential Manager, macOS Keychain, Secret Service on
  Linux): one entry per provider, service `telcontar.provider.<id>`, user `api_key`. Set it with
  `tct setup` or the app. With no usable keyring, telcontar refuses to store or read a key: there
  is no plain-text fallback.
- Only you set the provider and the key. No MCP tool can change them, so a model never chooses
  where its own calls go.
- To change or remove a provider, open **Settings**, **Your model**, then **Edit** beside it.
  **Remove this service and its key** deletes both at once. If it was the one in use, no provider is
  in use until you choose one. Without a reachable keyring, nothing is removed.
- Prices are yours, for estimates only. With no price, estimates give tokens only.

## Egress and sensitivity

**Egress** is document content leaving telcontar for a model. An AI client gets text through
`doc_text`, and a page as an image through `doc_image`. Telcontar checks each read and logs it (per
fragment for text), in the base's local index.
Local commands (`tct`, the app) and the local models are not egress.

- `[egress] mode = "local_only"` refuses text to every runtime, except the clients you list in
  `local_runtimes`. A client's name is `mcp:` followed by the name it gives itself in MCP (for
  example `mcp:claude-code`); `tct log` shows it in its **by** column for the changes that client
  made. Listing a client is your statement that it runs locally; telcontar cannot prove it.
- A base can be stricter in its `.tct/kb.toml`: `[egress] mode = "local_only"`, or
  `allowlist_dirs = ["Public", "Specs/Released"]` to serve text only from those folders.
- The built-in runtime sends what it reads to the provider you configured. Under local-only mode
  it is refused too, unless you list it as local.

**Sensitivity** is off by default. When `enabled = true`, each read by a runtime is checked:

- **Labels**: the Microsoft Purview sensitivity label of an Office file. `block` refuses the
  document, `mask` masks every kind of personal data in it.
- **Personal data**: e-mail addresses, phone numbers and IBANs (found by pattern), and person
  names (found by the local entity model). `mask` replaces them (`[EMAIL]`, `[PHONE]`, `[IBAN]`,
  `[PERSON]`); `block` refuses the document.
- A `person` rule that masks or blocks needs the local entity model to have read the document
  (`tct analyze` with `entities` routed `local`). Without it the read is refused
  (`pii_unchecked`): telcontar fails closed.
- A page image cannot be masked. When a rule masks or blocks, telcontar first reads the page with the
  [local text recognition](../user-guide/local-inference.md#scanned-pages), and refuses the image if it
  finds such data or cannot check it. It checks text only, not faces, signatures or handwriting.
- PDF labels are not read yet.

## Routing

Each analysis task runs either on this machine's CPU (`local`, with the
[local models](../user-guide/local-inference.md)) or through a model (`runtime`). You set it once,
for all bases. A task routed `local` whose model is not installed runs on the runtime (except `ocr`:
scans are then not read), and the job
report says so.

## Base settings: `.tct/kb.toml`

`tct init` writes this file. You can edit it by hand; telcontar keeps your comments and unknown
keys.

| Key | Meaning |
|---|---|
| `name` | Display name (default: the folder name). |
| `profile` | A built-in profile id, or `local` for the base's own `.tct/profile.md`. |
| `lang` | Pins the language for this base (`en`, `fr`, `de`). |
| `approval_mode` | A stricter approval mode for this base. It never loosens yours. |
| `auto_scan` | `false` stops the daemon from rescanning when files change. |
| `[budget] cap_tokens` | Most tokens one run of the built-in runtime may spend in this base (0: no cap). |
| `[egress]` | `mode` and `allowlist_dirs`, above. |
| `[discovery]` | `sample_ratio` (default 0.10) and `sample_cap` (default 30): the size of a discovery round. |
| `[trash] remind_days` | After how many days in the trash the app offers to delete files (default 60, 30 at least; 0: never). Also in the app's Settings. |

**`.tctignore`** at the base root excludes files and folders, with the same syntax as
`.gitignore`. `.tct/` and the trash are always excluded.
