# Spec — Domain profiles v2

A profile holds everything that depends on the domain: document types, roles, fields to extract, naming,
capitalisation thresholds, taxonomy templates. The engine itself knows no domain.

*References: MEC-22, Q-23, Q-28, Q-32, ADR-12, ADR-33. Code: `telcontar/core/profiles/`,
`telcontar/profiles/`. Every key, with its default and an example: [Profile
schema](../../../reference/profile-schema.md).*

## Format

A profile is a Markdown file with a YAML header. The header is data, checked by the Pydantic model
`ProfileDoc`; unknown keys are refused. The body holds free rules for the model, and the skills inject
it.

The package ships the JSON Schema of the header (`telcontar/core/profiles/schema-v1.json`). It is
generated from the model, and a test fails when the two differ.

## Built-in profiles

| Id | For | Taxonomy templates |
|---|---|---|
| `generic` | the default; neutral types | none |
| `is_it_project` | IS/IT projects; the reference case, with `domain_concept_types`, `ku_types` and `capitalisation` | `by_process`, `by_work_package` |
| `personal_files` | household papers | `by_life_domain` |
| `research_papers` | research | `by_activity` |

- The last three come from the 1.x TOML profiles, and extend nothing. They have labels in `en` and `fr`
  for each type.
- The 1.x field `provenance` ("why the document is here") is named `purpose`, so that it does not clash
  with the provenance of each field.
- No built-in profile fills `expected_documents` yet.
- A template is `telcontar/profiles/templates/<name>.yaml`: categories with `id`, `name` (`en`, `fr`,
  `de`) and `definition`. `taxonomy_save` with `template` makes a draft from it, in the language of the
  base ([Taxonomy tools](mcp-surface.md#taxonomy-tools)).

A base uses a built-in profile by its id, or its own `.tct/profile.md` (`profile = "local"` in
`kb.toml`), which can extend a built-in one. `kb.init` accepts only a built-in id.

## Rules

- **Validation.** A profile is checked at each load. The error `profile_validation` gives `{profile,
  errors}`; each error is `{pointer, message}`, with an RFC 6901 pointer into the header, and `line` and
  `column` for a YAML error. At most 50 errors are kept.
- **Limits.** 1 MiB per file. A BOM and CRLF are accepted. YAML anchors and aliases are refused.
- **Inheritance** (`extends`). A built-in id only, at most 8 levels, no cycle. The effective profile
  needs at least one document type. An inherited item cannot be removed.

    | Kind of value | Merge |
    |---|---|
    | scalar | the child wins |
    | map | key by key |
    | list of objects with an `id` | by `id`: the parent's order first, new ids after |
    | list of strings | union, the parent's first |
    | body | both, the parent's first |
    | `id`, `version`, `extends` | the child's |

- **Labels and descriptions** are one string, or a `{en, fr, de}` map. A missing language falls back to
  English, then to the id.
- **Field versions (ADR-33).** Each field definition has its own `version` (default 1). A person raises
  it when the *meaning* of the field changes. The values produced under the old version then become
  stale. Changing the importance makes nothing stale. A value made without the profile (`null`) is never
  stale for this reason. The `version` of the profile is for information only. See [Document
  state](document-state.md).
- **Capitalisation.** `dispositions` takes `reference`, `useful` and `contextual`, each from 0 to 1, in
  decreasing or equal order (default 0.75, 0.5, 0.2). Below `contextual`, a document is `no_value`.
  `durable` names the types of knowledge units that count as durable (default: `decision`, `definition`,
  `requirement`, `principle`, `lesson`, `commitment`).

## API

`telcontar.core.profiles`:

- `load_profile(ref, *, root=None)` returns a `Profile` with the inheritance applied. `ref` is a built-in
  id, or `"local"` with the `root` of the base. An unknown id or a missing file raises
  `profile_validation`.
- `Profile` is `{doc, body, lineage}`, with `label(lang)`, `document_type_ids()`, `required_fields()`,
  `importance(name)`, `field_version(name)` and `weights()`.
- `parse_document(text, name)` checks one file alone. `dump_document(doc, body)` writes it back: load,
  dump, load gives the same profile.
- `convert_toml(path)` converts a 1.x profile.

## Conversion of a 1.x profile

`tct profile convert <file.toml>` writes a version 1 profile:

| 1.x TOML | 2.x |
|---|---|
| `name` | `id` |
| `document_types` | the same, with plain string labels |
| `entities.role_taxonomy`, `entities.salient_cap` | `roles`, `salient_actor_cap` |
| `extraction.required`, `extraction.optional` | `fields`: required with importance 3, optional with importance 2. `type` is added as required |
| `synthesis.title`, `synthesis.sections` | `synthesis_template` |
| `synthesis.instructions`, `naming.instructions` | the sections `## Synthesis` and `## Naming` of the body |
| the field `provenance` | `purpose` |
| `entities.kinds`, `sinks`, `naming.convention`, `synthesis.template` | dropped |

## Editing in the app

The app edits the profile of the base, never the merged one: a form for the header, generated from the
schema, and a text area for the body. *Code: `telcontar/core/commands/profile.py`,
`views/app/Profile.jsx`, `views/shared/SchemaForm.jsx`.*

- **`profile.get {kb}`** returns `{profile, header, body, digest, builtins, json_schema}`. `digest` is
  the SHA-256 of `.tct/profile.md`, or `null` without a file. In that case the header is a new child,
  `<builtin>_local`, that extends the built-in profile of the base.
- **`profile.save {kb, header, body, digest}`** (user only; refused on a read-only base) returns the same
  shape. The body is at most 500,000 characters.
    1. The `digest` must match the file now, else `invalid_argument` with `reason: stale_digest`.
    2. The text is checked exactly as at loading. A refusal is `profile_validation`, and nothing is
       written.
    3. The file is written atomically, `kb.toml` switches to `profile = "local"`, and the history gets
       `profile.saved`.
- **The form** covers only what the schema uses. It shapes the value; the server checks it.

## Checking a draft

**`profile.check {kb, header, body}`** (read-only) makes the file text and checks it exactly as
`profile.save` does, and writes nothing. It returns `{valid, errors, document_types}`:
`document_types` lists the types of a valid draft, the inherited ones included. A
`profile_validation` refusal comes back as `valid: false` with its errors; another refusal, such as
`policy_locked`, is raised.

The MCP tool **`profile_draft(header?, body?, kb?)`** lets an assistant prepare a profile. Without
`header` it returns the `profile.get` result (`file`); with one, the `profile.check` result (`check`).
No tool saves a profile: the user does, in the app.

## Prepare a profile with the assistant

The journey of the prompt `profile` and the skill `tct-profile`:

- The draft extends a shipped profile and holds only the differences; inherited entries stay (one with the
  same `id` changes it, none can be removed). With a local profile already, it starts from that file, and
  saving replaces the whole file. It never copies document text.
- In the app, the checked draft waits behind "Open the profile", which fills the editor
  ([App & runtime](app-runtime.md#dialogue)). In another client, the user gets the draft and saves it with
  the editor of `tct app`. Only the user saves.
- Documents already analysed keep their values. To read them again: `analyze` with
  `{"reproduce_by": "*tct-analyse-document@*"}`, or `tct analyze --reproduce-by
  "*tct-analyse-document@*" --run`; every field is redone, so the assistant gives the estimate and asks
  first.

## Acceptance criteria

1. The three converted profiles validate and round-trip (load → dump → load) unchanged.
2. A base with `extends: is_it_project` and one extra type validates documents of both.
3. Editing a field definition marks exactly the dependent fields `stale` on a synthetic corpus.

*Tests: `test_profile_criterion_1…3` in `tests/journeys/test_phase30_acceptance.py`.*
