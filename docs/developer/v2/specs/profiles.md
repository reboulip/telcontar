# Spec — Domain profiles v2

Covers MEC-22, Q-23, Q-32, ADR-12, and the profile parts of UC-CAP (capitalisation criteria) and
6.7 (expected documents). Implemented in Phase 30; extended in Phases 34–36 as journeys need
fields.

## Format

A profile is a Markdown file with a YAML front matter: a `---` line, the YAML header, a `---`
line, then the Markdown body. The header is structured and validated by the Pydantic model
`ProfileDoc` (`telcontar/core/profiles/model.py`), which refuses unknown keys; only `schema` (always
`1`), `id` and `version` are required. The JSON Schema shipped in the package
(`telcontar/core/profiles/schema-v1.json`) is generated from that model, and a test fails if the two
drift apart. The body holds free-text rules that guide the model and are injected into skills as
references. Every key of the example below exists in the model (`label`, `description`, `extends`,
`document_types`, `roles`, `salient_actor_cap`, `fields`, `source_weights`, `naming`,
`domain_concept_types`, `ku_types`, `capitalisation`, `expected_documents`, `taxonomy_templates`,
`synthesis_template`), so later phases read keys that are already valid. A field definition also
takes a `version` (default 1, see the rules below), a `label` and a `description`.

```markdown
---
schema: 1
id: is_it_project
version: 4
label: { en: "IS/IT project", fr: "Projet SI", de: "IT-Projekt" }
extends: generic                       # optional; inherit then override
document_types:
  - { id: steering_minutes, label: { fr: "Compte rendu de COPIL" }, description: "…" }
roles: [author, sponsor, project_manager, supplier]
salient_actor_cap: 12
fields:                                 # extraction guardrails (required vs "if possible")
  title:  { required: true,  importance: 3 }
  date:   { required: true,  importance: 3, evidence_required: true }
  author: { required: false, importance: 2 }
source_weights: { filename: 0.4 }       # optional override of reliability weights
naming: { pattern: "{date:%Y-%m-%d}_{type}_{title}", max_length: 120 }
domain_concept_types: [application, work_package, deliverable, governance_body, milestone, risk]
ku_types: [architecture_principle, risk]           # added to the common typology
capitalisation:
  durable: [decision, architecture_principle, requirement, lesson, commitment]
  dispositions: { reference: 0.75, useful: 0.5, contextual: 0.2 }   # thresholds (Q-28)
expected_documents: [scoping_note, architecture_file, acceptance_report]
taxonomy_templates: [by_process, by_work_package]   # files under templates/ (Q-23)
synthesis_template: "…"
---

## Rules

- Un compte rendu de COPIL se range par date de séance.
- …
```

## Built-in profiles

| Id | Origin | Notes |
|---|---|---|
| `generic` | new | **default**; neutral types (report, minutes, presentation, spreadsheet, correspondence, contract, invoice, form, other); roles `author` and `mentioned`; fields `title`, `type` and `summary` required, `date` and `author` optional; no domain concept types |
| `is_it_project` | 1.x `is_it_project.toml` | reference case; gets `domain_concept_types`, `ku_types` and `capitalisation` (from the example above) |
| `personal_files` | 1.x `personal_files.toml` | converted, standalone |
| `research_papers` | 1.x `research_papers.toml` | converted, standalone |

The three converted profiles are standalone (no `extends`), with `en` and `fr` labels per document
type and `en`, `fr` and `de` labels for the profile. `expected_documents` is not filled in any
built-in profile yet. The 1.x field `provenance` ("why the document is here") is named `purpose` in
the built-ins, so it does not clash with per-field provenance.

Since Phase 35 (AJ1) `taxonomy_templates` names the starting points of a taxonomy:
`is_it_project` has `by_process` and `by_work_package`, `personal_files` has `by_life_domain`,
`research_papers` has `by_activity`, and `generic` has none. A template is a file
`telcontar/profiles/templates/<name>.yaml`: categories with `id`, `name` (`en`, `fr`, `de`) and
`definition`. `taxonomy_save` with `template` makes a draft from it, with the names in the language
of the base (see [MCP surface](mcp-surface.md#taxonomy-tools)).

Built-in profiles live in the package (`telcontar/profiles/*.md`, package data; `builtin_ids()`
lists them). A base uses one by id, or its own `.tct/profile.md` (`profile = "local"`), which may
`extends:` a built-in one. `kb.init` accepts only a built-in id for its `profile`.

## API

`telcontar.core.profiles`:

- `load_profile(ref, *, root=None)` returns a `Profile` (`extends` applied). `ref` is a built-in id,
  or `"local"` for `<root>/.tct/profile.md` (`Layout.profile_md`), which needs `root`. An unknown id
  raises `profile_validation`; `"local"` without a file raises `profile_validation` too.
- `Profile` is `{doc, body, lineage}` (`lineage` lists the ids, ancestors first). Its helpers are
  `label(lang)`, `document_type_ids()`, `required_fields()`, `importance(name)` (default 1),
  `field_version(name)` (an `int`, or `None` if the profile has no such field) and `weights()`
  (`DEFAULT_WEIGHTS` overridden by `source_weights`).
- `parse_document(text, name)` validates one file on its own and returns `(ProfileDoc, body, raw
  header)`. `dump_document(doc, body)` writes it back with default values left out and multi-line
  text as `|` blocks, so load → dump → load is unchanged.
- `convert_toml(path)` converts a 1.x profile (see below).

## Rules

- **Capitalisation** (Phase 36, AK3). `capitalisation.dispositions` takes the keys `reference`,
  `useful` and `contextual` only, each a value from 0 to 1, in non-increasing order: the value from
  which each disposition starts; below `contextual` it is `no_value`. A key left out takes its
  default (0.75, 0.5, 0.2); the order is checked together with the defaults. `capitalisation.durable`
  names the knowledge unit types counted as durable (default: `decision`, `definition`,
  `requirement`, `principle`, `lesson`, `commitment`).
- Validation on load; an invalid profile is refused with `profile_validation`. Its `data` is
  `{profile, errors}`; each error is `{pointer, message}`, the pointer an RFC 6901 JSON pointer into
  the header, plus `line` and `column` for a YAML syntax error. At most 50 errors are kept, and for
  a union (a label is a string or a map) only the deepest pointer.
- Limits: a file is at most 1 MiB; a BOM and CRLF line ends are accepted; YAML anchors and aliases
  are refused.
- **Per-field versions (ADR-33).** A stored value's `basis.profile_version` holds the `version` of
  its field definition (`fields.<f>.version`, default 1), which a person bumps by hand when the
  *meaning* of the field changes. An importance tweak does not mark values stale. `null` means the
  producer did not use the profile (pre-qualification), and such a value is never profile-stale. The
  profile-level `version` is informational only. Stale reasons are derived at read time, never
  stored: `content`, `profile`, `taxonomy`, `prompt` and `profile_mismatch`.
- Inheritance (`extends`): a built-in id only, to a depth of 8, with no cycle; a local profile cannot
  extend `local`. The merge works on the raw header dicts: for scalars the child wins; maps merge key
  by key; lists of objects with an `id` merge by `id` (parent order first, new ids after); lists of
  strings are the union (parent first); the bodies concatenate (parent first). `id`, `version` and
  `extends` stay the child's. The effective profile needs at least one document type. There is no way
  to remove an inherited item.
- Labels and descriptions are a plain string (the same in every language) or a `{en, fr, de}` map;
  a missing language falls back to English, then to the id.
- `tct profile convert <file.toml>` converts a 1.x TOML profile; it is tested on the three 1.x
  profiles. The mapping: `name` → `id`; `document_types` as they are (labels stay plain strings);
  `entities.role_taxonomy` → `roles`; `entities.salient_cap` → `salient_actor_cap`;
  `extraction.required` → fields required with importance 3; `extraction.optional` → importance 2;
  `type` is added as required, importance 3; `synthesis.title` and `sections` →
  `synthesis_template` (a Markdown skeleton); `synthesis.instructions` and `naming.instructions` →
  body sections `## Synthesis` and `## Naming`; the 1.x field `provenance` → `purpose`. Dropped:
  `entities.kinds`, `sinks`, `naming.convention` and `synthesis.template`. The converted profile
  has `version: 1`.
- The app edits the header through a form generated from the schema and the body as Markdown
  (Phase 37).

*Implemented in Phase 37 (AL2b; `profile.get` and `profile.save` in
`telcontar/core/commands/profile.py`, `local_profile` in `telcontar/core/profiles/loader.py`,
`views/app/Profile.jsx`, `views/shared/SchemaForm.jsx`).* The editor works on the base's own file,
never on the merged profile.

- **`profile.get {kb}`** (read-only) returns `{profile, header, body, digest, builtins,
  json_schema}`. `profile` is the `kb.toml` value (a built-in id or `local`); `header` and `body`
  are those of `.tct/profile.md` as written; `digest` is the SHA-256 of the file, `null` when there
  is none; `builtins` is `builtin_ids()` and `json_schema` is `schema-v1.json`. With no file, the
  header is a new child `{schema: 1, id: "<builtin>_local", version: 1, extends: "<builtin>"}`
  (`generic` when the base says `local` but has no file) and the body is empty.
- **`profile.save {kb, header, body, digest}`** (user only, refused on a read-only base) returns the
  same shape. `body` is at most 500,000 characters. Under the base's write lock the `digest` must
  match the file now (`null` when absent), else `invalid_argument` with `data.reason`
  `stale_digest`. The text `---\n<yaml header>---\n\n<body>\n` is then checked exactly as loading
  checks it, by `local_profile(text, name)` (the header schema, `extends` a built-in with no cycle
  and a depth of at most 8, the merge, the document types): a refusal is `profile_validation` and
  nothing is written. Then the file is written atomically, `kb.toml` switches to `profile =
  "local"` when it held a built-in id, and the history gets a `profile.saved` event `{id, version,
  extends}`. So on a base with a built-in profile, saving creates `.tct/profile.md` that extends
  it.
- **The form** follows the schema: `SchemaForm.jsx` covers only what `schema-v1.json` uses (`$ref`,
  `anyOf` with null, `const`, `enum`, string, integer, number and boolean, arrays, objects with
  `properties`, maps through `additionalProperties`; a new object starts with its required
  fields). The server checks everything; the form only shapes the value.

## Acceptance criteria

1. The three converted profiles validate and round-trip (load → dump → load) unchanged.
2. A base with `extends: is_it_project` and one extra type validates documents of both.
3. Editing a field definition marks exactly the dependent fields `stale` on a synthetic corpus.

*Executable in Phase 30, in `tests/journeys/test_phase30_acceptance.py`.*

- **Criterion 1**: `test_profile_criterion_1_the_converted_profiles_validate_and_round_trip`. The
  converted 1.x profiles validate, round-trip and agree with the built-in profiles.
- **Criterion 2**:
  `test_profile_criterion_2_a_base_extending_a_builtin_validates_both_sets_of_types`. A base whose
  local profile has `extends: is_it_project` and one extra type accepts both sets of types; a type
  outside the merged profile is a `profile_mismatch`.
- **Criterion 3**:
  `test_profile_criterion_3_editing_a_field_definition_marks_exactly_its_values_stale`. In a local
  profile, bumping `fields.summary.version` to 2 marks exactly the migrated `summary` values stale
  (reason `profile`) and no other field. The values come from the 1.x fixture migration, not from a
  generated corpus.
