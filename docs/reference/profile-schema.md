# Profile Schema Reference

This page lists every key of a profile header (schema 1), with its type, default and use. For what a
profile is and how to choose one, read [Domain Profiles](../user-guide/profiles.md). The design is in
the [Domain profiles spec](../developer/v2/specs/profiles.md).

## File format

A profile is one Markdown file:

1. a `---` line;
2. the **header**, in YAML;
3. a `---` line;
4. the **body**, in Markdown: free-text guidance for the model.

The Pydantic model `ProfileDoc` (`telcontar/core/profiles/model.py`) validates the header. It
refuses unknown keys. Only `schema`, `id` and `version` are required.

The body is returned as `body` by the resource `tct://kb/profile`, so a model reads it before an
analysis.

**Limits.** A file is at most 1 MiB. A UTF-8 BOM and CRLF line ends are accepted. YAML anchors and
aliases are refused.

## Annotated example

The header of the built-in `is_it_project` profile (`telcontar/profiles/is_it_project.md`),
abridged: three of its nine document types, and the first lines of its synthesis template.

```yaml
---
schema: 1                      # required; always 1
id: is_it_project              # required; a slug
version: 1                     # required; informational
label:                         # a string, or an {en, fr, de} map
  en: IS/IT project
  fr: Projet SI
  de: IT-Projekt
description: Corporate IS/IT project document corpus (PMO-flavoured).
document_types:                # the values of the `type` field
- id: communication_formelle
  label:
    en: Formal communication
    fr: Communication formelle
  description: Note, courrier ou annonce officielle adressée aux parties prenantes.
- id: releve_de_decision
  label:
    en: Decision record
    fr: Relevé de décision
  description: Compte rendu actant des décisions prises (instance, arbitrage).
- id: autre
  label:
    en: Other (specify)
    fr: Autres (préciser)
  description: Type non couvert ci-dessus ; préciser dans les attributs.
roles:                         # entity roles
- author
- mentioned
- sponsor
- chef_de_projet
- metier
- prestataire
- autre
salient_actor_cap: 5
fields:                        # the fields to produce, and their rules
  title:
    required: true
    importance: 3
  summary:
    required: true
    importance: 3
  purpose:
    required: true
    importance: 3
  type:
    required: true
    importance: 3
  date:
    importance: 2              # optional: `required` defaults to false
  author:
    importance: 2
domain_concept_types:          # the allowed `concept_type` values of a concept
- application
- work_package
- deliverable
- governance_body
- milestone
- risk
ku_types:                      # added to the common knowledge unit types
- architecture_principle
- risk
capitalisation:
  durable:                     # unit types that count as durable knowledge
  - decision
  - architecture_principle
  - requirement
  - lesson
  - commitment
  dispositions:                # thresholds: reference >= useful >= contextual
    reference: 0.75
    useful: 0.5
    contextual: 0.2
taxonomy_templates: [by_process, by_work_package]
synthesis_template: |-
  # Synthèse du projet

  ## Vue d'ensemble — objet du corpus et état d'avancement général
---
```

## Header fields

A **slug** matches `^[a-z][a-z0-9_]*$` and has at most 64 characters. A **label** is a plain string
(the same in every language) or a map with the optional keys `en`, `fr` and `de`. A missing language
falls back to English, then to the id.

| Key | Type | Required | Default | Meaning |
|---|---|---|---|---|
| `schema` | integer, always `1` | yes | — | The header format. |
| `id` | slug | yes | — | The profile id. A built-in profile is named by its file name (`telcontar/profiles/<id>.md`). |
| `version` | integer ≥ 1 | yes | — | Informational only. Staleness compares the version of each field, not this one. |
| `label` | label | no | the id | The display name of the profile. |
| `description` | label | no | none | A short description of the corpus. |
| `extends` | slug | no | none | A built-in profile to inherit from. See [Inheritance](#inheritance-extends). |
| `document_types` | list of document types | no | `[]` | The vocabulary of the `type` field. The effective profile needs at least one. |
| `roles` | list of strings | no | `[]` | The entity roles, listed in `tct://kb/profile`. |
| `salient_actor_cap` | integer ≥ 1 | no | none | Accepted and validated. No command reads it today. |
| `fields` | map of field name to field definition | no | `{}` | The fields to produce for a document, with their rules. |
| `source_weights` | map of source to number (0 to 1) | no | `{}` | Overrides the reliability weight of a field source. |
| `naming` | naming | no | none | The file naming convention. |
| `domain_concept_types` | list of strings | no | `[]` | The `concept_type` values a concept may carry. Empty: no concept type is accepted. |
| `ku_types` | list of strings | no | `[]` | Knowledge unit types added to the common ones. |
| `capitalisation` | capitalisation | no | none | The rules of the capitalisation journey. |
| `expected_documents` | list of strings | no | `[]` | Accepted and validated. No command reads it today. |
| `taxonomy_templates` | list of strings | no | `[]` | The templates a taxonomy draft may start from. |
| `synthesis_template` | string | no | none | Accepted and validated. No command reads it today. |

### Document type

| Key | Type | Required | Meaning |
|---|---|---|---|
| `id` | slug | yes | The value of the `type` field. Unique in the profile. |
| `label` | label | no | The display name (default: the id). |
| `description` | label | no | What the type covers. |

`doc_set_metadata` refuses a `type` value that the profile does not list, from any source, `human`
included. A stored `type` value that the profile does not list is stale, with the reason
`profile_mismatch`.

### Field definition

The key of the `fields` map is the field name. `doc_set_metadata` refuses a field that the profile
does not define.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `required` | boolean | `false` | A document's level rises above `L1` only once every required field has a value. An analysis asks for the required fields. A missing required field scores 0 in the reliability score; a missing optional field does not count. |
| `importance` | integer ≥ 0 | `1` | The weight of the field in the reliability score. |
| `evidence_required` | boolean | `false` | A value read from an `excerpt` or the `fulltext` needs evidence: a fragment and a quote. |
| `version` | integer ≥ 1 | `1` | The version of the field's meaning (ADR-33). A person bumps it by hand when the meaning changes. Values written under an older version become stale, with the reason `profile`. An `importance` change does not. |
| `label` | label | none | The display name of the field. |
| `description` | label | none | What the field holds. |

### Source weights

The keys are field sources. Each value replaces the default weight of that source in the
reliability score (a value from 0 to 1).

| Source | Default weight |
|---|---|
| `human` | 1.0 |
| `fulltext` | 0.9 |
| `embedded` | 0.8 |
| `excerpt` | 0.7 |
| `local_classifier`, `local_llm`, `migrated_1x` | 0.6 |
| `path`, `filename` | 0.4 |

### Naming

| Key | Type | Meaning |
|---|---|---|
| `pattern` | string | A file name pattern, such as `{date:%Y-%m-%d}_{type}_{title}`. A placeholder names a field; only `{date:…}` takes a format, made of `%Y`, `%m` and `%d`. |
| `max_length` | integer ≥ 1 | The longest file name. |

The health check (`tct://kb/check`) uses the profile's naming when no approved policy and no
taxonomy convention gives one.

In a file name, `{type}` gives the label of the type in the language of the base (else yours, else
English). A convention approved in an earlier version keeps the id of the type until you approve it
again.

### Capitalisation

| Key | Type | Default | Meaning |
|---|---|---|---|
| `durable` | list of strings | `decision`, `definition`, `requirement`, `principle`, `lesson`, `commitment` | The knowledge unit types that `capitalise_list` counts as durable. An empty list takes the default. |
| `dispositions` | map | `reference: 0.75`, `useful: 0.5`, `contextual: 0.2` | The value from which each disposition starts. Below `contextual`, a document has `no_value`. |

`dispositions` takes only the keys `reference`, `useful` and `contextual`, each from 0 to 1. A key
left out takes its default. The order `reference` ≥ `useful` ≥ `contextual` is checked with the
defaults included.

### Knowledge unit types

The common types are `decision`, `definition`, `requirement`, `principle`, `lesson`, `commitment`
and `reference_figure`. `ku_types` adds to them. `ku_upsert` accepts only a type of the merged list,
which `tct://kb/profile` shows.

### Taxonomy templates

Each name is a file `telcontar/profiles/templates/<name>.yaml` of the package: categories with `id`,
`name` (`en`, `fr`, `de`) and `definition`. `taxonomy_save` with `template` makes a draft from it.
The shipped templates are `by_process`, `by_work_package`, `by_life_domain` and `by_activity`.

## Inheritance (`extends`)

A profile may extend one built-in profile. The loader merges the raw headers, parent first:

- a scalar: the child's value wins;
- a map: merged key by key;
- a list of objects with an `id` (such as `document_types`): merged by `id`, parent order first,
  new ids after;
- a list of strings: the union, parent first;
- the bodies: the parent's, then the child's.

`id`, `version` and `extends` stay the child's. No key removes an inherited item. The merged header
is validated again, and it needs at least one document type.

`extends` names a built-in id only, never `local`. The chain has no cycle and a depth of at most 8.

## Built-in and base-local profiles

**Built-in profiles** ship in the package (`telcontar/profiles/*.md`). They are `generic` (the
default), `is_it_project`, `personal_files` and `research_papers`. All four are standalone (no
`extends`). `tct init --profile` and `kb_init` accept a built-in id only.

**A base-local profile** is the file `.tct/profile.md` of a base. The base uses it when its
`.tct/kb.toml` says `profile = "local"`. It differs from a built-in profile in these ways:

- It belongs to the base, and the user edits it. The profile editor of the app works on this file,
  never on the merged profile. Saving is for the user only, and it is refused on a read-only base.
- It may `extends` a built-in profile, and so state only what it changes.
- On a base with a built-in profile, the editor starts from a new child header,
  `{schema: 1, id: "<builtin>_local", version: 1, extends: "<builtin>"}`. Saving creates
  `.tct/profile.md` and switches `kb.toml` to `profile = "local"`.
- A save is checked as loading checks it. A refusal writes nothing.
- `profile = "local"` with no `.tct/profile.md` is an error (`profile_validation`).

**Converting a 1.x profile.** `tct profile convert <file.toml>` turns a 1.x TOML profile into this
format, on stdout or into `--output` (never overwritten).

## Validation errors

An invalid profile is refused with the error code `profile_validation`. Its `data` is
`{profile, errors}`:

- each error is `{pointer, message}`; `pointer` is an RFC 6901 JSON pointer into the header, empty
  for the whole header or a missing key;
- a YAML error (syntax, anchor, alias) adds `line` and `column`;
- at most 50 errors are kept; for a label (a string or a map) only the deepest pointer is kept.

Typical messages:

| Pointer | Message |
|---|---|
| (empty) | `a profile starts with a --- line` |
| (empty) | `the header is not closed by a --- line` |
| (empty) | `the header must be a YAML mapping` |
| (empty) | `the profile is larger than 1 MiB` |
| (empty), with `line` and `column` | `anchors and aliases are not allowed` |
| (empty) | `'id' is required` (a missing required key) |
| `/foo` | `Extra inputs are not permitted` (an unknown key) |
| `/fields/date/importance` | `Input should be greater than or equal to 0` |
| `/extends` | `cannot extend 'local' here` (also a cycle, or a chain deeper than 8) |
| `/document_types` | `a profile needs at least one type` |

An unknown profile id is `profile_validation` too; its hint lists the built-in ids.

## Schema file

The JSON Schema of the header is `telcontar/core/profiles/schema-v1.json`. It is generated from
`ProfileDoc` (`schema_text()` in `telcontar/core/profiles/model.py`), and a test
(`tests/core/test_profiles.py`) fails if the two drift apart. The app's profile form follows this
schema.
