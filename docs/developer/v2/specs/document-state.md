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
    "basis": {"content_id": "sha256:…", "profile_version": 3, "taxonomy_version": null}
  }
}
```

- `doc_set_metadata` refuses a field without `source` and `confidence`; `evidence` is required for
  `excerpt` / `fulltext` sources when the profile marks the field as evidence-required.
- When a better model arrives, only fields whose `producer` matches the old model are re-analysed
  (`tct analyze --reproduce-by <producer>`).
- Human edits never get overwritten by a model; a model may only add a competing proposal, shown
  as a conflict in the app.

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
