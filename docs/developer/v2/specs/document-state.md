# Spec — Document state, provenance and reliability

What telcontar knows about each document, where each value comes from, and how far to trust it. This page also
specifies the scan, the token budget, the analysis worklists and `tct status`.

*References: MEC-03, MEC-04, MEC-05, MEC-12, ADR-24, ADR-31 to ADR-34.*

## Two independent axes (MEC-03)

The **file axis** says what the scan observes. The **knowledge axis** says what telcontar knows. Nothing derived is
stored: states, levels, scores and `stale` are computed at each read, so a rebuild gives the same answers.

### File axis

| State | Definition |
|---|---|
| `new` | on disk, never seen |
| `unchanged` | same path, same content |
| `modified` | same path, other content: a new version |
| `moved` | same content, other path, and the old path is gone |
| `missing` | tracked, absent from the disk |
| `duplicate` | same content at two live paths or more |
| `ignored` | excluded by `.tctignore` |

The first match wins: `ignored`, then `missing`, then the change that the latest completed scan recorded (`new`,
`modified` or `moved`), else `unchanged`. `duplicate` is a separate flag of a live document (neither missing nor
ignored), so it combines with the others.

A `missing` document keeps its records. When it comes back at its own path it reads `unchanged` or `modified`;
anywhere else it reads `moved`.

### The scan

*Code: `telcontar.core.state.scan`, `classify`, `status`. The semantics and their limits are in
[ADR-31](../decisions.md#adr-31-file-axis-state-semantics).*

`kb.scan` is a job. Its phases are walk, fingerprint, classify, commit, prequalify (then the texts are
indexed for the search) and finish. Each is durable before
the next starts.

- **Fingerprints.** A cached hash is used again only when the path, size and mtime are the same and the file is not
  *racy* (its mtime is within 2 s of the moment it is looked at). A racy file is hashed again at the next scan. So a
  scan of an unchanged base hashes nothing else, and writes no record line.
- **Moves** are paired by content in three passes: same file name (NFC, case ignored), then same parent folder, then
  lexical order.
- **Protected paths.** A path in an unreadable folder, a nested base or a link, or a file that could not be hashed,
  never becomes `missing`.
- **Interrupted scans.** `kb.scan` resumes the same job. Walk, fingerprint and classify start again and use the stored
  hashes. Commit, prequalify and finish replay the stored change set, so a `moved` file does not read as `unchanged`.
- **Cancel** works only before the commit. After it, the scan finishes.
- **Cloud-only files** (OneDrive, SharePoint) are downloaded only when no valid fingerprint exists. On Windows the scan
  then releases the copies that it downloaded itself, if they did not change. A failed release is counted in `errors`
  and never stops the scan. This is not verified on a real OneDrive folder.

The result of the job:

| Field | Meaning |
|---|---|
| `scan_id` | the job id |
| `counts` | the states of **all** documents after the scan, with `duplicate`; an unchanged base reports `unchanged = N` |
| `hashed_files`, `hashed_bytes` | what was hashed |
| `prequalified`, `embedded_reads` | the documents on which the L1 sweep wrote, and the files it opened. After a crash they count only the replayed call |
| `cloud_downloaded`, `cloud_released` | cloud files |
| `skipped` | `links`, `sub_bases`, `unreadable` (sockets and devices included), `undecodable` |
| `errors`, `duration_ms` | `{path, reason}` per failure; the time |

### Knowledge axis

| Level | What telcontar knows | Cost |
|---|---|---|
| `L0` inventoried | path, size, dates, fingerprint | none |
| `L1` pre-qualified | what the name, the path and the embedded metadata tell | none, local |
| `L2` skimmed | type, date, title, short summary, probable category, from an excerpt | low |
| `L3` analysed | full record, entities, concepts, knowledge units, from the full text | high |
| `L4` validated | the record, confirmed by a person | human time |

| Marker | Set when | Cleared when |
|---|---|---|
| `stale` | the content or the profile changed since the analysis that gave a field | the field is produced again |
| `failed` | the text cannot be extracted, with a reason | a retry succeeds |
| `excluded` | the user or a model sets the document aside from analysis | the user includes it again |
| `quarantined` | the document waits for a person's decision; the file stays in place | the user releases it |
| `trashed` | a plan moved the file to `.tct/bin/`; its file state is then `missing` | restore, or undo of the plan |

Only the documents that justify it go up a level. A change destroys nothing: it flags what to review.

**The level of a document** is the weakest level among its required fields (required by the profile), never under its
floor. *Code: `telcontar.core.state.knowledge`.*

- **The floor** is `L1` when the document and its content both carry the stamp of the current pre-qualification, else
  `L0`.
- If a required field has no value, or the profile requires none, the level is the floor.
- A stale value still counts.

| Source of the value | Level |
|---|---|
| `filename`, `path` | `L1` |
| `embedded` | `L2`: it outranks an excerpt, so a reading at `L2` could not replace it |
| `excerpt`, `local_classifier`, `migrated_1x` | `L2` |
| `fulltext`, `local_llm` | `L3` |
| `human` | `L4` |

**Stale reasons** of a field, in this order: `content`, `profile`, `taxonomy`, `prompt`, `profile_mismatch`.

- `content`: the value comes from other bytes.
- `profile`: the definition of the field changed. The version is that of the **field**, not of the profile, and `null`
  means that the producer did not use the profile
  ([ADR-33](../decisions.md#adr-33-profile-versions-are-per-field)).
- `taxonomy`, `prompt`: reserved. No value has these versions today.
- `profile_mismatch`: the `type` is not one of the profile's document types.

### Pre-qualification (L1)

It runs in every scan, after the commit. It is deterministic, local and free: no model, no network. It writes three
fields, `title`, `author` and `date`, with the producer `tct-prequal@1`. It never reads the profile.
*Code: `telcontar.core.state.prequal`, `telcontar.core.extraction.embedded`.*

| Deduced from | Source | Stored on | `title` | `author` | `date` |
|---|---|---|---|---|---|
| the file name | `filename` | the document, because each copy has its own name | 0.5 | – | 0.6 |
| the folder names | `path` | the document | 0.4 | – | 0.5 |
| embedded metadata | `embedded` | the content: duplicates share it (ADR-24) | 0.8 | 0.7 | 0.8 |

- **What it visits:** the live documents that changed in this scan or have no current stamp, and the contents without a
  stamp. It opens a file once. A transient read error leaves the content without a stamp, so the next scan tries again.
  A file that is encrypted, corrupt or too large gives no facts, and is stamped.
- **One source per field.** The file name wins over the folder, because two sources of equal weight would flip the value
  at every scan. A folder title skips generic names (`scans`, `Documents`, `Downloads`).
- **Dates** are ISO prefixes, as precise as the text (`YYYY`, `YYYY-MM`, `YYYY-MM-DD`). From embedded metadata, only
  `created` counts. A day-first date is read only when it is unambiguous (`03-04-2026` gives the year). Month names are
  not read.
- **Titles** lose dates, version tokens (`v2`, `rev 1`), status words (`final`, `brouillon`, `entwurf`) and copy markers
  (`copie`, `(2)`), in English, French and German. A generic name (`IMG_1234`, `scan`, a long hex name) gives no title.
- **Tool defaults** are dropped: `User`, `Administrateur`, `Microsoft Office User`, `Untitled`, `Document1`,
  `PowerPoint Presentation` and the like, in three languages. The raw metadata stays in `content.embedded`.
- When the rules change, change `PREQUAL_PRODUCER`: every record is then processed again.

**Embedded readers** never raise, and never log file content. The first bytes give the format:

| Format | Read | Limits |
|---|---|---|
| Office Open XML | `docProps/core.xml` | 1 MiB; XML with a DOCTYPE or an ENTITY is refused |
| PDF | the document information, in the reader process | 50 MiB; 10 s |
| `.eml` | `Subject`, `From`, `Date` | recognised by its name |

Dates become `YYYY-MM-DDTHH:MM:SSZ` (UTC). Text is one line of at most 500 characters.

## Provenance per field (MEC-04)

Every metadata field stores a value **and** where it comes from:

```json
"fields": {
  "date": {
    "value": "2026-03-14",
    "source": "fulltext",            // filename | path | embedded | excerpt | fulltext |
                                     // local_classifier | local_llm | human | migrated_1x
    "producer": "claude-sonnet-x / tct-analyse-document@3",   // model or rule + skill/prompt version
    "at": "2026-12-01T10:00:00Z",
    "confidence": 0.92,               // 0..1; human = 1.0
    "evidence": [{"fragment": "sha256:…#page=1", "quote": "Compte rendu du 14 mars 2026"}],
    "basis": {"content_id": "sha256:…", "profile_version": 3, "taxonomy_version": null,
              "prompt_version": null}
  }
}
```

- `basis` says what the value was derived from. `source` is one of the nine above. A `human` value always has the
  confidence 1.0.
- When a better model arrives, `tct analyze --reproduce-by <producer>` analyses again only the fields of the old one.

**Placing a new value** (`place_field`). The first rule that matches applies:

| Current value | New value | What happens |
|---|---|---|
| none | any | the new value is adopted |
| the same | the same | nothing: a rescan never rewrites a record |
| any | `human` | adopted. A former `human` value goes to `proposals` |
| `human` | from a model | goes to `proposals`: **a model never overwrites a human value** |
| stronger source, same content | weaker | goes to `proposals` |
| otherwise | | adopted. The former value goes to `proposals` when it rests on the same content |

`proposals` holds at most 5 per field, the newest. A reader sees the merged value of the document and content records:
the strongest source, then the newest, then the content record.

### Writing fields and states

`doc.set_metadata` and `doc.set_state` are the only commands that write a field or a trust marker. They need a live
document. *Code: `telcontar.core.commands.doc_write`.*

**`doc.set_metadata`** takes 1 to 50 fields, each `{value, source, confidence?, evidence [{fragment, quote}],
producer?}` with at most 10 pieces of evidence.

- Every name must be a field of the profile. Otherwise the call is `invalid_argument` with `data.errors`, and **nothing
  is written**. The same holds for a `type` value that is not a document type of the profile, from any source, `human`
  included; the error lists the valid ids.
- A caller may give the sources `excerpt`, `fulltext`, `local_classifier`, `local_llm` and `human`. The core deduces the
  others itself.
- A value that is not human needs a `confidence` and a `producer`. From `excerpt` or `fulltext` it also needs evidence,
  when the profile field has `evidence_required`.
- The core computes `basis`. The value goes to the content record, so every duplicate shares it.
- The history gets `doc.metadata`.

**`doc.set_state`** takes one of these; the history gets `doc.state`:

| `state` | Effect | Who |
|---|---|---|
| `exclude`, `quarantine` | sets the marker | any actor |
| `include`, `release` | clears it | a person |
| `validate` | rewrites each current field value as a `human` one, which takes it to `L4` | a person |

See the [Trust rule](safety-policy.md#trust-rule).

## Document and content records (ADR-24)

Two records describe a file. *Code: `telcontar.core.documents`; the line format is in
[Repository](repository.md#record-files).*

| Record | Key | Holds |
|---|---|---|
| document | `doc_id` | one lineage: `path`, `content_id`, `first_seen`, `last_change` (`{kind, at, scan, from}`), `missing`, `versions`, `locations`, `fields`, `proposals`, `markers` (`excluded`, `quarantined`, `trashed`), `prequal` |
| content | `content_id` | the bytes: `size`, `fields`, `proposals`, `markers` (`failed`: `{reason, at}`), `embedded` (raw metadata), `prequal` |

- **Where a field lives.** A field deduced from the name or the path belongs to the document; any other to the content.
  So the analysis is shared, and a human edit of a content field applies to every duplicate.
- `versions` and `locations` keep the history of the lineage. An entry has `until` and `scan`, null while it is current.
- An operation that changes nothing writes nothing. `mark_missing` keeps the first stamp. A move or an edit clears
  `missing`.
- A stored record that no longer fits its schema raises `kb_invalid`. Unknown keys are accepted.

### Text extraction

`telcontar.core.extraction.text` gives the whole text of a file, from the [text cache](repository.md#local-state) or
from the live file.

| Format | Reader |
|---|---|
| `.txt`, `.md`, `.csv` | UTF-8 (a BOM is accepted, bad bytes are replaced) |
| `.docx`, `.pptx` | `lxml`: headings, lists, tables, text boxes, accepted changes; slide titles, charts and notes |
| `.xlsx`, `.xls` | `openpyxl` and `xlrd`: one table per sheet |
| `.pdf` | PDFium (`pypdfium2`), one form feed after each page, so page numbers stay absolute |
| `.html`, `.epub`, `.ipynb`, `.zip` | `lxml` and the standard library; a ZIP gives the text of the files it holds, not of the ZIPs in it |
| `.eml` | the standard library: main headers and plain body, no attachments |
| `.msg` | `extract_msg` |
| others | plain text when the bytes are text; an image or a sound has no text; else `unsupported` |

Scanned pages (PNG, JPEG and TIFF files, and PDF pages with no text layer) get their text later, from the
local recognition: see [Local inference](local-inference.md#scanned-pages).

**The reader process.** Only `.txt`, `.md` and `.csv` are decoded in the daemon. Every other file is parsed in a
separate process (`telcontar.core.extraction.process`, readers in `formats.py`; [ADR-42](../decisions.md#adr-42-files-are-parsed-in-a-reader-process)).
The daemon sends the bytes that it opened and checked, not a path. A parse that hangs is stopped with its process. A
reader that dies is started again once, then the file is `corrupt`. A reader without work for 60 s is stopped, and its
memory goes back to the system.

A failure has one stable reason: `encrypted`, `corrupt`, `too_large` (200 MB), `suspicious_archive` (a ZIP entry of 10 MB
or more with a ratio above 100), `timeout` (30 s) or `unsupported`.

- Every reason but `timeout` sets the `failed` marker. A failed content is not tried again, unless the caller asks
  (`retry_failed`). A success clears the marker.
- A file that changed since the scan, or a transient read error, gives no text and no marker.
- An empty text (a scan, an image) is not a failure.
- A reader that cannot start is an `internal` error, not a `corrupt` file.

How the text is cut into fragments is in [Knowledge model](knowledge-model.md#fragments-mec-19-q-30).

## Reliability (MEC-05)

Per field `f` of document `d`:

```latex
r(d,f) = w_{source}(f) \cdot c(d,f)
```

`w_source` is the weight of the source, and `c` the stored confidence. An aggregate (folder, type, base) is a mean
weighted by the importance `i(f)` that the profile gives each field:

```latex
R(S) = \frac{\sum_{d \in S} \sum_{f} i(f) \, r(d,f)}{\sum_{d \in S} \sum_{f} i(f)}
```

| Source | Default weight |
|---|---|
| human | 1.0 |
| fulltext | 0.9 |
| embedded | 0.8 |
| excerpt | 0.7 |
| local_classifier, local_llm, migrated_1x | 0.6 |
| path, filename | 0.4 |

- A profile may change the weights of this score (`source_weights`). The choice of the value itself always uses the
  defaults.
- A missing required field scores 0. A missing optional field counts for nothing. A stale value still counts.
- A folder counts every document below it. The result has `base`, `by_field`, `by_type` and `by_folder`, as fractions
  from 0 to 1, or null when there is nothing to measure.
- `at_root` holds the live documents that are in no folder, as `{key: ".", value, documents}`, or null when there are
  none. `by_folder` has no entry for them.
- Each entry of `by_folder`, and `at_root`, also has `units`: the knowledge units of its documents, the rejected ones
  left out. Two copies of one content each count its units, so both folders do. In `by_type`, `units` is 0.

## Budget (MEC-12)

*Code: `telcontar.core.budget`.*

- **Estimate first.** Before a bulk operation the user sees the tokens: the sum of the fragment tokens (`ceil(chars / 4)`),
  plus 400 output tokens per item. Full reads are never cut: the estimate shows the cost first.
- **Price.** The bundled price table is **empty on purpose**: no price that nobody verified is shipped. Without a price
  the estimate gives tokens only (`price_usd` is null, never 0). A price entry is in USD per million tokens, matched by
  the longest prefix of the model name.
- **Cap.** `cap_tokens` in `kb.toml` limits the estimate of **one run** (0: no cap). Above it, `budget_exceeded` with
  `data` `{estimate, cap_tokens}`. From `warn_ratio` of the cap, the result has a warning.
- **Ledger.** The local table `ledger` records the tokens of the local stages, for reports. The cap never reads it. The
  model pass of a runtime writes nothing there.

## Analysis worklists and the read-once rule

`kb.analyze` prepares a worklist, and a runtime reads it. *Code: `telcontar.core.analysis.worklist`. Decisions:
[ADR-34](../decisions.md#adr-34-analysis-worklist-read-once-budget-and-local-stages). The MCP side is the
[Analysis contract](mcp-surface.md#analysis-contract).*

- **Current at a depth.** A document is left out when every required field has a value that is not stale and that a
  reading at this depth could not improve: the level of its source reaches the depth, or its weight is at least that of
  the reading (`excerpt` 0.7 at `L2`, `fulltext` 0.9 at `L3`). So an `embedded` value is current at `L2` and wanted at
  `L3`. Graph writes are not part of the rule.
- **What is read.** `L2` reads the first fragments, up to 2,000 tokens, at least one. `L3` reads every fragment.
- **Read once.** The key of a reading is the document, the depth and the hash of the fragment. A fragment is offered at
  most twice, and never again once its item is done. So an edited document is offered only its changed fragments, and
  `L3` after `L2` reads again.
- **What counts as an offer.** A non-local actor reads a fragment of a served item with `doc.text`: the count goes up
  once per serving, however many pages, and once for several worklists that wait for the same text. The item becomes
  `read`. A batch that nobody reads, a blocked reading and a reading by a person (CLI, app) do not count. Within one
  worklist an item is still served at most twice, read or not.
- **Reproduce.** With `reproduce_by`, the fields of that producer are wanted again, and the read-once rule does not
  apply. An identical value keeps its time, so such an item is served twice and then skipped.
- **Serving.** `worklist.next` gives whole items up to `batch_tokens`. Before each batch it checks every item against the
  live base: gone or changed is `gone`; nothing more to find is `done`; served twice in this worklist, or no fragment left to
  offer, is `skipped`.
- **Counts:** `current`, `blocked` (the [egress policy](safety-policy.md#egress-dep-03) would refuse the text), `skipped`
  and `failed`.

## `tct status`

`kb.status` gives the state of a base. `tct status --json` and the MCP tool `kb_status` return the same result, whose
schema is the model `KbStatus` (`v` 1).

| Field | Holds |
|---|---|
| `kb`, `filters` | `{id, name, profile}`; the filters applied |
| `last_scan` | `{scan_id, at, counts}` or null |
| `jobs` | the queued, running and interrupted jobs: `{job_id, kind, state, progress {done, total}}` |
| `documents` | `{tracked, live}` |
| `files` | the number per file state, ignored documents included |
| `knowledge` | `levels` (`L0` to `L4`) and `markers`, for live documents only; `trashed` counts all |
| `reliability` | see [Reliability](#reliability-mec-05) |
| `suggestions` | at most three `{text, command}` |
| `readme`, `readme_hint` | the state of the [identity sheet](repository.md#base-identity-sheet-readmemd), and why tct leaves the file alone |

It holds no absolute path and no time of the run, so it is the same after `tct rebuild`.

**Filters** combine with AND:

- `path`: a folder of the base, and everything below it. The CLI also takes a path relative to the current folder, or an
  absolute one.
- `state`: a file state, a level or a marker. Several values match if any of them matches.
- `type`: the exact document type.

An unknown value is `invalid_argument`; the hint lists the values.

**Suggestions** are fixed rules, in this order: an interrupted scan (`tct scan`), new documents to analyse, stale
documents to produce again, duplicates (`tct duplicates`). A command is named only where the rule has one.
The documents to analyse are those in the file state `new`, at level `L0` or `L1`, and not marked `failed`: a file
stays `new` until the next scan even once analysed, and one whose text could not be read is left out.

**Human output:** a title line, three tables (`Files`, `Knowledge`, `Reliability`), then one line per pending job, per
suggestion, and for the README when tct leaves it alone.

## Acceptance criteria

1. On every synthetic corpus, after scripted mutations (move, rename, modify, delete, copy), the file axis of every
   document equals the ground truth (100 %).
2. A rescan of an unchanged 10,000-file corpus hashes no file and finishes in under 10 s on the CI runner.
3. Deleting `state.db` and running `tct rebuild` yields an identical `tct status --json`.
4. `kb_status` and `tct status --json` validate against the same JSON schema.

`tests/journeys/test_phase29_acceptance.py` checks 1, 2 and 3 on the S corpora; `tests/core/test_commands_status.py`
checks 3 and 4 on the result of `kb.status`. The time in criterion 2 has no test: it was measured once, at about 1.0 s for
10,000 small files, without the pre-qualification.
