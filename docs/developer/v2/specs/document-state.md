# Spec — Document state, provenance and reliability

Covers MEC-03, MEC-04, MEC-05, MEC-12, and the `tct status` / `kb_status` output. Implemented in
Phases 29 (file axis, L0–L1), 30 (status, reliability), 33 (L2–L3, provenance in analysis).

## Two independent axes (MEC-03)

The **file axis** says what the scan observes; the **knowledge axis** says what telcontar knows.

### File axis

| State | Definition | Detected by |
|---|---|---|
| `new` | On disk, never seen | path unknown, content unknown |
| `unchanged` | Same path, same fingerprint | size + mtime match, or hash match |
| `modified` | Same path, different fingerprint: a new version | path known, hash differs |
| `moved` | Same fingerprint, other path | hash known, old path gone |
| `missing` | Tracked, absent from disk | path not found, hash not found elsewhere |
| `duplicate` | Same fingerprint at several paths | ≥ 2 live locations per `content_id` |
| `ignored` | Excluded by `.tctignore` | pathspec match |

`duplicate` combines with the others (a new file can be a duplicate of a known one). A `missing`
document keeps its records; it becomes `moved` if it reappears.

*Derivation implemented in Phase 29 (`telcontar.core.state.status`: pure functions over the
projection in `state.db`).*

- The state is never stored. `state.db` keeps the raw inputs (`ignored`, `missing_*`,
  `last_change_*`), and `StateDB.documents_with_state(latest_scan)` returns every document row plus
  `state`, `duplicate` and `from`. That is why deleting `state.db` and rebuilding gives the same
  data.
- First match wins: `ignored` (the path matches the current `.tctignore`); then `missing` (the
  document is marked missing); then, when `last_change.scan` is the latest completed scan, the kind
  of that change (`new`, `modified` or `moved`); otherwise `unchanged`. The caller passes
  `latest_scan`, the id of the latest completed scan (taken from the history's `scan` events), or
  `None` before the first one.
- `duplicate` is a separate flag. It is true only for a live document (neither missing nor ignored)
  whose content is shared by at least two live documents. `from` is the old path of a document
  whose state is `moved`, else null.

*Scan implemented in Phase 29 (`telcontar.core.state.scan` and `classify`; the semantics are
recorded in [ADR-31](../decisions.md#adr-31-file-axis-state-semantics)).*

- **`kb.scan`** runs the scan as a job; the `scan_id` is the `job_id`. The job result is
  `scan_id`; `counts` (`new`, `unchanged`, `modified`, `moved`, `missing`, `ignored`, `duplicate`);
  `hashed_files` and `hashed_bytes`; `prequalified` (the documents on which the pre-qualification
  wrote a line) and `embedded_reads` (the files it opened); `cloud_downloaded` and
  `cloud_released`; `skipped` (`links`, `sub_bases`, `unreadable`, `undecodable`); `errors` (each
  `{path, reason}`); and `duration_ms`.
- `counts` is the distribution of the derived states over **all** documents after the scan, plus the
  derived `duplicate` total, so an unchanged rescan reports `unchanged = N`. `skipped.unreadable`
  also counts special files (sockets, devices). `errors` lists files that could not be read,
  folders that could not be read, and failed cloud releases.
- **Phases**, each durable before the next starts: walk (with a fresh `.tctignore`), fingerprint,
  classify, commit, prequalify (the L1 sweep, described under
  [Knowledge axis](#knowledge-axis)) and finish. Fingerprint and commit work in batches, and each
  batch is a checkpoint.
- **Durability.** The change set and the ids of the documents to create are stored in the local
  `scan_work` table. A crash leaves the job `running`; when the engine keeps jobs durably (see
  [`state.db`](repository.md#statedb)), a writable `kb.open` marks it `interrupted`, and `kb.scan`
  resumes it under the same job id. Walk, fingerprint and classify start again and
  reuse the hashes stored in `scan_work`. Commit, prequalify and finish replay the stored change
  set and never classify again, so a `moved` file does not read as `unchanged`. Every change is
  idempotent.
- **Cancellation** applies only in walk, fingerprint and classify. Once the commit starts, the scan
  finishes.
- **Finish.** The scan releases the cloud copies it downloaded, counts, appends one `scan` event
  (see [Journal](repository.md#journal); it is skipped if a replay finds its `scan_id` already
  there) and clears its `scan_work`.
- **Fingerprints.** The `fingerprints` table caches `(path, size, mtime_ns, content_id)`. An entry
  is reused only when a document is at the same exact path, the size and mtime are unchanged, the
  path is not in `fp_untrusted`, and the file is not racy (its mtime is within 2 s of the moment it
  is looked at, before or after). A racy file is hashed and marked untrusted, so the next scan hashes it again. An
  unchanged rescan therefore hashes nothing but racy files and writes no record line. The entry of
  a tracked path is kept even when the document is ignored or missing, so un-ignoring a folder does
  not mean hashing it again.
- **Classification** is a pure function over the documents the records know and the files the walk
  found. Order, first match wins: same path (`unchanged` or `modified`); a missing document whose
  own path holds a file (`present` or `modified`); content moves, paired in three passes (same
  file name under NFC and case folding, then same parent folder, then lexical order); `new`;
  `missing`. Ignored documents get no change. A protected path (an unreadable folder, a nested
  base, a link, a file that could not be hashed) never becomes `missing`. The limits are listed in
  ADR-31.
- A `missing` document that reappears at its own path with the same content is `present` again and
  reads `unchanged`; with other content it reads `modified`; anywhere else it reads `moved`.
- **Cloud-only files** (OneDrive, SharePoint) are downloaded and hashed only when no valid cached
  fingerprint exists. A `CloudPolicy` releases the local copy afterwards, only for a file this scan
  downloaded and only if its size and mtime are unchanged since it was hashed. `NullCloudPolicy`
  (every OS but Windows) does nothing. `WindowsCloudPolicy` sets the UNPINNED attribute (`0x100000`)
  and clears PINNED (`0x80000`), keeping the other bits. A release failure never stops the scan:
  it is counted in `errors`. The Windows behaviour is not verified against a real OneDrive folder.
- **`doc.list`** lists the documents with `state`, `duplicate`, `from` and `level`, derived on every
  call, so it always agrees with the `counts` of the last scan. It filters by `state` (any of),
  `level` and `path_prefix` (a case-sensitive plain prefix), and pages by keyset on `doc_id`. It
  works on a read-only base. `level` is provisional (the analysis phases refine it): `L1` only when
  the document record and its content record both carry the pre-qualification stamp of the
  producer `tct-prequal@1`, else `L0`. It is computed from the projection, with no column of its
  own. A document scanned before the pre-qualification existed is `L0` until the next scan
  pre-qualifies it.

### Knowledge axis

| Level | What telcontar knows | Cost |
|---|---|---|
| `L0` inventoried | path, size, dates, fingerprint | none |
| `L1` pre-qualified | deductions from name, path and embedded metadata (Office author, PDF title, dates) | none, local |
| `L2` skimmed | type, date, title, short summary, probable category, from an excerpt | low |
| `L3` analysed | full record, entities, concepts, knowledge units, from the full text (by fragments) | high |
| `L4` validated | record confirmed by a human, in whole or in part | human time |

Markers, at any level:

| Marker | Set when | Cleared when |
|---|---|---|
| `stale` | content, profile or taxonomy changed since the analysis that produced a field | field re-produced |
| `failed` | extraction or analysis impossible (encrypted, corrupt, DLP-blocked), with a reason | successful retry |
| `excluded` | the user excludes the document from analysis | user re-includes |
| `quarantined` | to re-analyse, or awaiting a human decision, with a reason; the file stays in place | user decision |

Each level costs more than the previous one: only documents that justify it go up. A change
destroys nothing; it flags what to review (`stale`).

Level rules:

- A document's level is the **lowest level that covers all its required fields** (required per the
  profile). L4 needs every required field confirmed by a human; partial human validation is shown
  per field, not as a level.
- `stale` is computed per field from `(content_id, profile_version, taxonomy_version,
  prompt_version)` recorded in each field's provenance.

*L1 pre-qualification implemented in Phase 29 (`telcontar.core.state.prequal` and
`telcontar.core.extraction.embedded`; the placement is recorded in
[ADR-32](../decisions.md#adr-32-l1-pre-qualification-where-deductions-live)).*

- **What runs.** The scanner's `prequalify` hook is `telcontar.core.state.prequal.prequalify`, wired
  in `kb.scan`. It runs once per scan, after the commit phase and the projection catch-up, with no
  lock held. It takes the base write lock only to write, in chunks (200 documents, 50 contents).
  Its deductions are cheap and deterministic: no model, no network, nothing leaves the machine. It
  is one idempotent sweep, replayed after a crash. It never touches `last_change`, `missing` or the
  file state.
- **Documents.** The sweep selects the live documents (neither missing nor ignored) that have no
  stamp of the current producer, or whose last change was made by this scan (`new`, `moved` or
  `modified`). It writes their `filename` and `path` deductions as fields (nothing is written when
  the value is the same) and stamps the document (`prequal`) if it has no stamp of the current
  producer.
- **Contents.** The sweep selects the contents that have no stamp of the current producer and a
  live document. It opens the file once, through the first live copy that opens, stores the raw
  dict in `content.embedded` if it differs, writes the `embedded` deductions as fields, and stamps
  the content. A transient `OSError` leaves the content unstamped, so the next scan tries again (a
  warning is logged, with no path and no content). A copy whose size is not the size of the content
  record is skipped, unstamped. A file that is unreadable as a format, encrypted, corrupt or over
  the size caps gives no facts, and the content is stamped all the same.
- **Where a deduction lives.** Three field names exist at this level: `title`, `author` and `date`.
  The producer is `tct-prequal@1`. Each value's `basis` holds the current `content_id`; the profile,
  taxonomy and prompt versions are null, because this level is profile-agnostic until Phase 30.

| Deduced from | Source | Stored on | Why |
|---|---|---|---|
| The file name | `filename` | Document record | It depends on where the file is: each copy keeps its own. |
| The folder names | `path` | Document record | Same reason. |
| Embedded metadata | `embedded` | Content record | The bytes are the same: duplicates share the analysis (ADR-24). |

- **One source per field per document.** `filename` and `path` weigh the same (0.4) and
  `place_field` replaces on a tie, so two sources that wrote one field would flip it at every scan.
  The file name therefore wins: a folder title is a fallback only when the file name gives no
  title, and a folder date only when it gives no date. A folder title skips date-only and generic
  folder names (`scans`, `Documents`, `Downloads`…).

| Source | `title` | `author` | `date` |
|---|---|---|---|
| `filename` | 0.5 | — | 0.6 |
| `path` | 0.4 | — | 0.5 |
| `embedded` | 0.8 | 0.7 | 0.8 |

- **Dates** are ISO prefixes, as precise as the text: `YYYY`, `YYYY-MM` or `YYYY-MM-DD`. From
  embedded metadata, the date is the date part (UTC) of `created` only: `modified` is not a date of
  the document. A day-first date in a name (`14.03.2026`) is read only when it is unambiguous
  (`03-04-2026` gives its year only). Month names are not read.
- **Titles** come from the file name without its extension, after dropping dates, version tokens
  (`v2`, `version 3`, `rev 1`), status words (`final`, `draft`, `brouillon`, `entwurf`…) and copy
  markers (`copy`, `copie`, `kopie`, `(2)`) in English, French and German. A generic name
  (`IMG_1234`, `Doc1`, `scan`, `Screenshot…`, a long hex name) gives no title.
- **Embedded readers.** `read_embedded(stream, name="")` returns the five keys `title`, `author`,
  `created`, `modified` and `last_modified_by`, or `None` for "no facts". It never raises and never
  logs file content. The format comes from the first bytes: `PK\x03\x04` is Office Open XML (it
  reads `docProps/core.xml` only, when the member's declared size is at most 1 MiB; XML with a
  DOCTYPE or ENTITY is refused), and `%PDF-` within the first KiB is a PDF (`pdfminer.six`, loaded
  on first use, for a file of at most 50 MiB; every Flate stream is capped at 8 MiB once decoded, and a
  bad, truncated or larger stream ends the read with no facts, so pdfminer's repair of damaged
  streams is off). An `.eml` has no magic number: it is read when its
  name ends in `.eml` and its headers give at least one of `Subject`, `From` and `Date`. Dates are
  normalised to `YYYY-MM-DDTHH:MM:SSZ` (UTC), a date that does not parse is dropped, and text is a
  single line, stripped of control characters and cut at 500 characters.
- **Placeholders.** The `embedded` deductions drop a title or an author that is a tool default
  (case and spaces do not matter): `User`, `Utilisateur`, `Benutzer`, `admin`, `Administrator`,
  `Administrateur`, `Owner`, `Microsoft Office User`, `Untitled`, `Unbenannt`, `Sans titre`,
  `Titre du document`, `PowerPoint Presentation` (and its French and German names),
  `Document<n>`, `Dokument<n>`, `Untitled<n>`, `Unbenannt<n>`, `Sans titre<n>`,
  `Presentation<n>` (also `Présentation`, `Präsentation`) and `Microsoft Word|Excel|PowerPoint - …`.
  The raw `content.embedded` keeps what the file says.
- **Level.** The provisional level of a document is `L1` only when both its document record and its
  content record carry a stamp of the current producer, else `L0` (`status.level`; `doc.list`
  shows it). Bump `PREQUAL_PRODUCER` whenever the rules change: every record then counts as
  unstamped and is processed again.
- **Zero-write rescan.** A rescan that changed nothing writes no record line, opens no file, and
  reports `prequalified = 0` and `embedded_reads = 0`. `prequalified` counts the documents on which
  this call wrote a line; after a crash and a resume, the two numbers describe only the call that
  was replayed. So they come out short when the scan is killed at `prequal_done` or inside the
  sweep and then resumed: the records are complete and identical, but the `scan` history event does
  not carry these two numbers. The limits of this level are listed in ADR-32.

## Provenance per field (MEC-04)

Every metadata field stores a value **and** its provenance:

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

- `doc_set_metadata` refuses a field without `source` and `confidence`; `evidence` is required for
  `excerpt` / `fulltext` sources when the profile marks the field as evidence-required.
- When a better model arrives, only fields whose `producer` matches the old model are re-analysed
  (`tct analyze --reproduce-by <producer>`).
- Human edits never get overwritten by a model; a model may only add a competing proposal, shown
  as a conflict in the app.

*Implemented in Phase 29 (`telcontar.core.provenance`).*

- A field value (`FieldValue`) holds `value` (any JSON value; NaN and infinity are refused),
  `source`, `confidence` (0 to 1), `evidence` (a list of `{fragment, quote}`), `basis`, `producer`
  (not empty) and `at` (an ISO timestamp with a time zone). A `human` value must have confidence
  1.0, else it fails validation. Unknown keys survive a round trip.
- `basis` holds `content_id` (a valid content id), `profile_version` and `taxonomy_version` (an
  integer or null) and `prompt_version` (a string or null). The example above gained
  `prompt_version`, which the first version of this spec left out.
- The nine sources are the ones in the example. `DEFAULT_WEIGHTS` holds the default weights listed
  under [Reliability](#reliability-mec-05); `strength` returns the weight of a value's source, and
  `place_field` uses the defaults.
- **Placing a value** (`place_field`, applied to a record's `fields` and `proposals`; it returns
  whether anything changed):

    - No current value: the new value becomes the value.
    - A new value identical to the current one, `at` aside: nothing changes, so a rescan never
      rewrites a record.
    - A new `human` value becomes the value. A current `human` value moves to `proposals`. A
      replaced model value is not kept.
    - A current `human` value and a new value from any other source: the new value goes to
      `proposals`, unless it says the same as the human value. A human value is never overwritten
      by a model.
    - Otherwise, when the current source is strictly stronger than the new one and both have the
      same `basis.content_id`: the new value goes to `proposals` (unless it equals the current
      value). A value derived from other bytes replaces the current one.
    - In every other case the new value replaces the current one.
- `proposals[field]` holds one entry per `(producer, value)` and at most 5, the newest kept. A
  proposal that repeats an existing one, `at` aside, changes nothing; one that differs in anything
  else replaces it as the newest entry. When a value is adopted, a proposal that says the same is
  dropped.
- `merged_fields(doc, content)` gives the value a reader should see for each field, taken from the
  document record and its content record: the strongest source wins, then the newest `at`, then the
  content record.
- **Staleness is computed, never stored.** `is_stale(field, current_basis)` is true when any of the
  four `basis` keys differs from the current basis. The comparison is plain inequality, `null`
  included: a field made without a prompt version is stale once a prompt version exists.

## Document and content records (ADR-24)

*Implemented in Phase 29 (`telcontar.core.documents`).*

Two records describe a file. They are the `data` of the `doc` and `content` record lines
([Repository](repository.md#record-files)); no level and no `stale` flag is stored in either.

- A **document record** is keyed by `doc_id` (a ULID) and is one file's lineage. It follows the file
  across moves and modifications. Its keys: `path` (current, base-relative, `/`), `content_id`,
  `first_seen` (`{at, scan}`), `last_change` (`{kind, at, scan, from}`: `kind` is `new`, `modified`
  or `moved`, and `from` is the old path of a move, else null), `missing` (`{at, scan}` or null),
  `versions`, `locations`, `fields`, `proposals`, `markers` (`excluded`, `quarantined`) and
  `prequal` (`{producer, at}` or null).
- A **content record** is keyed by `content_id` and holds what is known about a file's bytes. Its
  keys: `size`, `fields`, `proposals`, `markers` (`failed`: `{reason, at}` or null), `embedded` (the
  raw metadata read from the file itself, or null: the keys `title`, `author`, `created`,
  `modified` and `last_modified_by`, each a string or null, the two dates as
  `YYYY-MM-DDTHH:MM:SSZ`) and `prequal` (`{producer, at}` or null).
- Duplicates are several document records that share one `content_id`.
- **Where a field lives.** A field deduced from the file's location (source `filename` or `path`)
  belongs to the document record, because two copies of one file have different names. A field
  from any other source belongs to the content record. Each repository refuses the other kind with
  `invalid_argument`. The product consequence is that analysis is shared: a human edit of a content
  field applies to every duplicate of that content (ADR-24).
- `versions[]` and `locations[]` keep the history of the lineage. An entry has `until` (the `at` of
  the change that closed it) and `scan` (the scan that closed it). Both are null while the entry is
  current. The invariant `path` = the `path` of the location whose `until` is null holds after
  every operation.
- **Operations** (`DocumentRepository`; a scan id is a non-empty string, a ULID by convention). An
  operation that changes a record writes one `upsert`; one that changes nothing writes nothing.

    - `create(path, content_id, scan)` starts a lineage with a new `doc_id`. A caller may pass the
      `doc_id` (keyword-only): the scanner stores the ids of the documents it is about to create, so
      a replay after a crash finds them again. It must be non-empty and not used by a live document.
    - `record_move(doc_id, new_path, scan)` closes the current location, opens the new one, sets
      `last_change` to `moved` with `from`, and clears `missing`. It does nothing if the path is
      the current one.
    - `record_modification(doc_id, new_content_id, scan)` pushes the old content id to `versions`
      (closed at this change), keeps the `doc_id`, sets `last_change` to `modified` and clears
      `missing`. It does nothing if the content id is the current one.
    - `mark_missing(doc_id, scan)` is sticky: a document already missing keeps its first `missing`
      stamp. `mark_present` clears `missing` and leaves `last_change` alone.
    - `set_field`, `set_marker` and `set_prequal` change the fields (through `place_field`), the
      `excluded` / `quarantined` markers and the pre-qualification stamp.
- `ContentRepository` has `ensure(content_id, size)` (creates the record, or returns the existing
  one untouched), `set_field`, `set_failed(content_id, reason)` (`None` clears the marker; the same
  reason twice keeps the first `at`), `set_embedded` and `set_prequal`.
- `index_by_path()` gives `{path: doc_id}` for every document, missing ones included (a present
  document wins over a missing one on the same path). `index_by_content()` gives
  `{content_id: [doc_id…]}` for the documents that are not missing.
- A path given to an operation must be non-empty, relative, and without a `..` segment, else
  `invalid_argument`.
- A stored record that no longer fits its schema raises `kb_invalid` when it is read. The error
  `data` is `{kind, id, errors}` with at most five problems. Unknown keys do not fail validation.

## Reliability (MEC-05)

Per field `f` of document `d`:

```latex
r(d,f) = w_{source}(f) \cdot c(d,f)
```

`w_source` is the strength of the source (default weights below, overridable by the profile), `c`
the stored confidence; a missing required field scores 0. Aggregates (folder, type, base) are
weighted means using the profile's field importance `i(f)`:

```latex
R(S) = \frac{\sum_{d \in S} \sum_{f} i(f) \, r(d,f)}{\sum_{d \in S} \sum_{f} i(f)}
```

| Source | Default weight |
|---|---|
| human | 1.0 |
| fulltext | 0.9 |
| embedded | 0.8 |
| excerpt | 0.7 |
| local_classifier, local_llm | 0.6 |
| migrated_1x | 0.6 |
| path, filename | 0.4 |

Shown in `tct status`, per folder in the dashboard map, and in `tct://kb/status`.

## Budget (MEC-12)

- A ledger (`state.db` table, summarised into history) of tokens spent per operation and per
  document, with producer and, when known, price.
- **Estimate before any bulk operation**: tokens = Σ fragment token counts (tokenizer estimate,
  4 chars ≈ 1 token fallback) × passes; price from a bundled price table for known models, else
  tokens only. Shown before `analyze` starts (APP-05) and returned by the tool.
- Per-base cap (`kb.toml [budget]`): a job that would exceed it stops before starting and asks.
- Full reads never truncate a document: when full analysis is requested, every fragment is read;
  the estimate shows the cost first.

## `tct status`

Human output (illustrative):

```text
Base « Projet SIRH » · profile is_it_project · 1,248 documents tracked
Files      : 37 new · 5 modified · 12 moved · 2 missing · 64 duplicates
Knowledge  : L0 210 · L1 402 · L2 318 · L3 296 · L4 22 · 41 stale · 9 failed
Reliability: 61 % (type 88 % · date 71 % · author 34 %)
Taxonomy   : plan v3 · 1,106 placed · 142 outside plan
Suggestion : analyse the 37 new documents (≈ 0.4 M tokens) → tct analyze --new
```

- Filters: `--path <folder>`, `--state <file-state|level|marker>`, `--type <type>`.
- `--json` returns the same data as `kb_status` (one schema, versioned).
- Suggestions are deterministic rules (new → analyse; stale → reproduce; duplicates → bundles
  journey; outside plan → ventilate), at most three, ordered by expected value.
- Related commands: `tct log`, `tct show <doc>`, `tct diff <date|history-id>` (what changed in
  records and on disk since that point, from history).

## Acceptance criteria (used by Phases 29–30 tests)

1. On every synthetic corpus, after scripted mutations (move, rename, modify, delete, copy), the
   file axis of every document equals the ground truth (100 %).
2. A rescan of an unchanged 10,000-file corpus hashes no file and finishes in under 10 s on the CI
   runner (target; recalibrate once measured in POC phase).
3. Deleting `state.db` and running `tct rebuild` yields an identical `tct status --json`.
4. `kb_status` and `tct status --json` validate against the same JSON schema.

*Executable in Phase 29: `tests/journeys/test_phase29_acceptance.py` (`test_phase29_journey`).* It
copies a corpus, scans it with the product handler (L1 pre-qualification included), rescans without
change, applies the seeded mutations of `benchmarks/corpusgen/mutate.py`, scans again, and then
throws the index away. It runs on the three S corpora (`sirh`, `household`, `labo`) with the
`default` mutation set, and on `sirh` S with the `relocations` and `contents` sets. The same
journey on `sirh` M with the `default` set is behind `pytest.mark.slow`.

- **Criterion 1** is covered: every path is compared with the oracle on `state`, `from`,
  `content_id` and `duplicate`, and nothing hides in `not_asserted` but `.tctignore` and the
  clutter files.
- **Criterion 2**: the "hashes no file" half is covered. An unchanged rescan hashes nothing, opens no
  file, writes zero record lines and appends exactly one `scan` event. The "10,000 files in under
  10 s" half has no test. It was measured once during the sprint, at about 1.0 s for 10,000 small
  files, without the L1 hook.
- **Criterion 3** is covered with `doc.list` and `dump_projection()`, since `tct status --json`
  does not exist yet: with `state.db` set aside (and its `-wal` and `-shm` files), reopening the
  base and `kb.rebuild` give the same projection and the same listing.
- **Criterion 4** has no test: neither `kb_status` nor `tct status` exists yet.
