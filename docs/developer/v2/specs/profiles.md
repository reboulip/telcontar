# Spec — Domain profiles v2

Covers MEC-22, Q-23, Q-32, ADR-12, and the profile parts of UC-CAP (capitalisation criteria) and
6.7 (expected documents). Implemented in Phase 30; extended in Phases 34–36 as journeys need
fields.

## Format

A profile is a Markdown file with a YAML front matter. The header is structured and validated by
a JSON Schema shipped in the package (`telcontar/core/profiles/schema-v1.json`); the body holds
free-text rules that guide the model and are injected into skills as references.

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
| `generic` | new | **default**; neutral types (report, minutes, presentation, spreadsheet, correspondence, contract, invoice, form, other); no domain concept types |
| `is_it_project` | 1.x `is_it_project.toml` | reference case; gets KU types, capitalisation criteria, expected documents, two taxonomy templates |
| `personal_files` | 1.x `personal_files.toml` | adds a by-life-domain taxonomy template |
| `research_papers` | 1.x `research_papers.toml` | adds a by-topic template |

Built-in profiles live in the package (`telcontar/profiles/*.md`). A base uses one by id, or its
own `.tct/profile.md` (`profile = "local"`), which may `extends:` a built-in one.

## Rules

- Validation on load; an invalid profile is refused with the JSON-pointer of each error.
- `version` increments on every edit; field provenance records the profile version, so a profile
  change marks affected fields `stale` (only fields whose definition changed).
- Inheritance: lists merge by `id`; maps merge key by key; `rules` bodies concatenate (parent
  first).
- Labels and descriptions are translatable (`{en, fr, de}`); a missing language falls back to
  English, then to the id.
- `tct profile convert <file.toml>` converts a 1.x TOML profile; the converter ships with the
  migration and is tested on the three 1.x profiles.
- The app edits the header through a form generated from the schema and the body as Markdown
  (Phase 37).

## Acceptance criteria

1. The three converted profiles validate and round-trip (load → dump → load) unchanged.
2. A base with `extends: is_it_project` and one extra type validates documents of both.
3. Editing a field definition marks exactly the dependent fields `stale` on a synthetic corpus.
