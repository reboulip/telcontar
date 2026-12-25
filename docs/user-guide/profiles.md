# Domain Profiles

A **profile** adapts telcontar to one kind of corpus. It says which document types exist, which
fields each document should get, which roles people play, which concepts and knowledge units
matter, how files are named, and which taxonomy templates to start from. Everything
domain-specific lives there, so the same engine serves a project folder, a household archive or a
research library.

A profile is one Markdown file: a YAML header (the structured part) and a Markdown body (free-text
rules that the model reads before it analyses a document). Every key is in the
[Profile schema reference](../reference/profile-schema.md).

## Built-in profiles

| Id | For | Required fields | Taxonomy templates |
|---|---|---|---|
| `generic` (default) | any folder: reports, minutes, presentations, spreadsheets, correspondence, contracts, invoices, forms | `title`, `type`, `summary` | none |
| `is_it_project` | an IS/IT project: decisions, steering committee decks, working documents, formal communication | `title`, `type`, `summary`, `purpose` | `by_process`, `by_work_package` |
| `personal_files` | household papers: invoices, contracts, bank statements, payslips, tax, health | `title`, `type`, `summary`, `purpose` | `by_life_domain` |
| `research_papers` | a research library: articles, preprints, theses, reviews, datasets | `title`, `type`, `summary`, `purpose` | `by_activity` |

`purpose` says why the document is in the folder. A document's
[knowledge level](how-it-works.md#knowledge-levels) depends on the required fields of its profile.

## Choose a profile

Pick it when you create the base:

```bash
tct init <folder> --profile is_it_project
```

The setup wizard and the app's **Add a folder** form offer the same list. An administrator can limit
the list ([Enterprise deployment](enterprise.md)).

## Adapt a profile to one base

A base can have its own profile, `.tct/profile.md`. It usually **extends** a built-in profile and
states only what changes:

```markdown
---
schema: 1
id: my_project
version: 1
extends: is_it_project
document_types:
  - { id: test_report, label: { en: "Test report", fr: "Rapport de test" } }
---

## Rules

- A test report is filed by the date of the test campaign.
```

The base uses it when its `.tct/kb.toml` says `profile = "local"`.

The easiest way is the app: **Settings → Edit the profile of this base**. It shows a form for the header and a
text area for the body. On a base with a built-in profile, saving creates `.tct/profile.md` that
extends it, and switches the base to it. A profile with an error is refused, with the place of
each error, and nothing is written.

### Prepare a profile with the assistant

The assistant can propose the document types and fields that fit your documents. In the app, open
**Conversations**, pick **Prepare a profile**, then **Send**. In another AI runtime, start the prompt `profile`
or ask for it. A discovery of the base first gives a better result.

It reads a small sample and checks its draft, but it cannot save it. In the app, click **Open the profile**:
the editor shows the draft. Read it, then **Save the profile**: nothing changes before that. In another
client, it gives you the draft, which you enter and save in the same editor.

Documents already analysed keep their values. To read them again with the new types, ask the assistant, or
run `tct analyze --reproduce-by "*tct-analyse-document@*" --run`. Every field is redone, at the full cost.

The file is plain text, so an assistant that can write files (Claude Code, for example) can also edit it
directly. Telcontar does not check the text then: open the profile editor afterwards and save, it shows each
error with its place.

The profile file travels with the folder, like the rest of `.tct/`.

### When you change a field

Each field definition has its own `version`. Raise it by hand when the **meaning** of the field
changes: the values produced under the old meaning become `stale`, and `tct status` counts them.
A change of importance alone marks nothing stale.

## Profiles from telcontar 1.x

1.x profiles were TOML files. Convert one with:

```bash
tct profile convert my_profile.toml --output profile.md
```

The three 1.x profiles are already converted: they are the built-in `is_it_project`,
`personal_files` and `research_papers`.
