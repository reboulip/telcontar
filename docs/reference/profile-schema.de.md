# Referenz des Profilschemas

Diese Seite listet jeden Schlüssel im Kopf eines Profils (Schema 1) mit Typ, Vorgabe und Verwendung
auf. Was ein Profil ist und wie Sie eines wählen, steht unter [Profile](../user-guide/profiles.md).
Der Entwurf steht in der [Spezifikation der Profile](../developer/v2/specs/profiles.md) (englisch).

## Dateiformat

Ein Profil ist eine einzige Markdown-Datei:

1. eine Zeile `---`;
2. der **Kopf**, in YAML;
3. eine Zeile `---`;
4. der **Text**, in Markdown: frei formulierte Anleitung für das Modell.

Das Pydantic-Modell `ProfileDoc` (`telcontar/core/profiles/model.py`) prüft den Kopf. Es lehnt
unbekannte Schlüssel ab. Nur `schema`, `id` und `version` sind Pflicht.

Die Ressource `tct://kb/profile` liefert den Text als `body`; ein Modell liest ihn also vor einer
Analyse.

**Grenzen.** Eine Datei ist höchstens 1 MiB groß. Ein UTF-8-BOM und CRLF-Zeilenenden werden
akzeptiert. YAML-Anker und -Aliase werden abgelehnt.

## Kommentiertes Beispiel

Der Kopf des mitgelieferten Profils `is_it_project` (`telcontar/profiles/is_it_project.md`),
gekürzt: drei seiner neun Dokumenttypen und die ersten Zeilen seiner Synthesevorlage.

```yaml
---
schema: 1                      # Pflicht; immer 1
id: is_it_project              # Pflicht; ein Slug
version: 1                     # Pflicht; zur Information
label:                         # eine Zeichenkette oder eine Zuordnung {en, fr, de}
  en: IS/IT project
  fr: Projet SI
  de: IT-Projekt
description: Corporate IS/IT project document corpus (PMO-flavoured).
document_types:                # die Werte des Feldes `type`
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
roles:                         # die Rollen der Entitäten
- author
- mentioned
- sponsor
- chef_de_projet
- metier
- prestataire
- autre
salient_actor_cap: 5
fields:                        # die zu füllenden Felder und ihre Regeln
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
    importance: 2              # optional: `required` ist standardmäßig false
  author:
    importance: 2
domain_concept_types:          # die erlaubten Werte von `concept_type`
- application
- work_package
- deliverable
- governance_body
- milestone
- risk
ku_types:                      # ergänzen die gemeinsamen Typen von Wissenseinheiten
- architecture_principle
- risk
capitalisation:
  durable:                     # Typen, die als dauerhaftes Wissen zählen
  - decision
  - architecture_principle
  - requirement
  - lesson
  - commitment
  dispositions:                # Schwellen: reference >= useful >= contextual
    reference: 0.75
    useful: 0.5
    contextual: 0.2
taxonomy_templates: [by_process, by_work_package]
synthesis_template: |-
  # Synthèse du projet

  ## Vue d'ensemble — objet du corpus et état d'avancement général
---
```

## Felder des Kopfes

Ein **Slug** entspricht `^[a-z][a-z0-9_]*$` und hat höchstens 64 Zeichen. Eine **Bezeichnung** ist
eine einfache Zeichenkette (in jeder Sprache dieselbe) oder eine Zuordnung mit den optionalen
Schlüsseln `en`, `fr` und `de`. Fehlt eine Sprache, gilt Englisch, dann die Kennung.

| Schlüssel | Typ | Pflicht | Vorgabe | Bedeutung |
|---|---|---|---|---|
| `schema` | Ganzzahl, immer `1` | ja | — | Das Format des Kopfes. |
| `id` | Slug | ja | — | Die Kennung des Profils. Ein mitgeliefertes Profil heißt wie seine Datei (`telcontar/profiles/<id>.md`). |
| `version` | Ganzzahl ≥ 1 | ja | — | Nur zur Information. Die Veraltung vergleicht die Version jedes Feldes, nicht diese. |
| `label` | Bezeichnung | nein | die Kennung | Der Anzeigename des Profils. |
| `description` | Bezeichnung | nein | keine | Eine kurze Beschreibung des Bestands. |
| `extends` | Slug | nein | keine | Ein mitgeliefertes Profil, von dem geerbt wird. Siehe [Vererbung](#inheritance-extends). |
| `document_types` | Liste von Dokumenttypen | nein | `[]` | Der Wortschatz des Feldes `type`. Das wirksame Profil braucht mindestens einen. |
| `roles` | Liste von Zeichenketten | nein | `[]` | Die Rollen der Entitäten, aufgelistet in `tct://kb/profile`. |
| `salient_actor_cap` | Ganzzahl ≥ 1 | nein | keine | Akzeptiert und geprüft. Kein Befehl liest den Wert heute. |
| `fields` | Zuordnung von Feldname zu Felddefinition | nein | `{}` | Die Felder, die für ein Dokument zu füllen sind, mit ihren Regeln. |
| `source_weights` | Zuordnung von Quelle zu Zahl (0 bis 1) | nein | `{}` | Ersetzt das Zuverlässigkeitsgewicht einer Feldquelle. |
| `naming` | Benennung | nein | keine | Die Regel für Dateinamen. |
| `domain_concept_types` | Liste von Zeichenketten | nein | `[]` | Die Werte von `concept_type`, die ein Konzept tragen darf. Leer: Kein Konzepttyp wird akzeptiert. |
| `ku_types` | Liste von Zeichenketten | nein | `[]` | Typen von Wissenseinheiten, zusätzlich zu den gemeinsamen. |
| `capitalisation` | Wissenssicherung | nein | keine | Die Regeln des Ablaufs „Wissen sichern“. |
| `expected_documents` | Liste von Zeichenketten | nein | `[]` | Akzeptiert und geprüft. Kein Befehl liest den Wert heute. |
| `taxonomy_templates` | Liste von Zeichenketten | nein | `[]` | Die Vorlagen, von denen ein Entwurf des Ablageplans ausgehen darf. |
| `synthesis_template` | Zeichenkette | nein | keine | Akzeptiert und geprüft. Kein Befehl liest den Wert heute. |

### Dokumenttyp

| Schlüssel | Typ | Pflicht | Bedeutung |
|---|---|---|---|
| `id` | Slug | ja | Der Wert des Feldes `type`. Eindeutig im Profil. |
| `label` | Bezeichnung | nein | Der Anzeigename (Vorgabe: die Kennung). |
| `description` | Bezeichnung | nein | Was der Typ umfasst. |

`doc_set_metadata` lehnt einen Wert für `type` ab, den das Profil nicht aufführt, gleich aus welcher
Quelle, `human` eingeschlossen. Ein gespeicherter Wert für `type`, den das Profil nicht aufführt,
ist veraltet, mit dem Grund `profile_mismatch`.

### Felddefinition

Der Schlüssel der Zuordnung `fields` ist der Feldname. `doc_set_metadata` lehnt ein Feld ab, das das
Profil nicht definiert.

| Schlüssel | Typ | Vorgabe | Bedeutung |
|---|---|---|---|
| `required` | Wahrheitswert | `false` | Ein Dokument steigt erst über `L1`, wenn jedes Pflichtfeld einen Wert hat. Eine Analyse fragt nach den Pflichtfeldern. Ein fehlendes Pflichtfeld zählt 0 im Zuverlässigkeitswert; ein fehlendes optionales Feld zählt nicht. |
| `importance` | Ganzzahl ≥ 0 | `1` | Das Gewicht des Feldes im Zuverlässigkeitswert. |
| `evidence_required` | Wahrheitswert | `false` | Ein Wert aus einem `excerpt` oder dem `fulltext` braucht einen Beleg: ein Fragment und ein Zitat. |
| `version` | Ganzzahl ≥ 1 | `1` | Die Version der Bedeutung des Feldes (ADR-33). Ein Mensch erhöht sie von Hand, wenn sich die Bedeutung ändert. Werte aus einer älteren Version veralten, mit dem Grund `profile`. Eine Änderung von `importance` bewirkt das nicht. |
| `label` | Bezeichnung | keine | Der Anzeigename des Feldes. |
| `description` | Bezeichnung | keine | Was das Feld enthält. |

### Gewichte der Quellen

Die Schlüssel sind Feldquellen. Jeder Wert ersetzt das vorgegebene Gewicht dieser Quelle im
Zuverlässigkeitswert (ein Wert von 0 bis 1).

| Quelle | Vorgegebenes Gewicht |
|---|---|
| `human` | 1,0 |
| `fulltext` | 0,9 |
| `embedded` | 0,8 |
| `excerpt` | 0,7 |
| `local_classifier`, `local_llm`, `migrated_1x` | 0,6 |
| `path`, `filename` | 0,4 |

### Benennung

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `pattern` | Zeichenkette | Ein Muster für Dateinamen, etwa `{date:%Y-%m-%d}_{type}_{title}`. Ein Platzhalter nennt ein Feld; nur `{date:…}` nimmt ein Format aus `%Y`, `%m` und `%d`. |
| `max_length` | Ganzzahl ≥ 1 | Der längste Dateiname. |

Der Gesundheitscheck (`tct://kb/check`) nutzt die Benennung des Profils, wenn weder eine genehmigte
Richtlinie noch eine Regel des Ablageplans eine vorgibt.

In einem Dateinamen gibt `{type}` die Bezeichnung des Typs in der Sprache der Basis an (sonst Ihrer,
sonst Englisch). Eine in einer früheren Version genehmigte Namensregel behält die Id des Typs, bis Sie
sie erneut genehmigen.

### Wissenssicherung

| Schlüssel | Typ | Vorgabe | Bedeutung |
|---|---|---|---|
| `durable` | Liste von Zeichenketten | `decision`, `definition`, `requirement`, `principle`, `lesson`, `commitment` | Die Typen von Wissenseinheiten, die `capitalise_list` als dauerhaft zählt. Eine leere Liste nimmt die Vorgabe. |
| `dispositions` | Zuordnung | `reference: 0.75`, `useful: 0.5`, `contextual: 0.2` | Der Wert, ab dem jede Einstufung beginnt. Unter `contextual` hat ein Dokument `no_value`. |

`dispositions` nimmt nur die Schlüssel `reference`, `useful` und `contextual`, jeweils von 0 bis 1.
Ein ausgelassener Schlüssel nimmt seine Vorgabe. Die Reihenfolge `reference` ≥ `useful` ≥
`contextual` wird einschließlich der Vorgaben geprüft.

### Typen von Wissenseinheiten

Die gemeinsamen Typen sind `decision`, `definition`, `requirement`, `principle`, `lesson`,
`commitment` und `reference_figure`. `ku_types` ergänzt sie. `ku_upsert` akzeptiert nur einen Typ
der zusammengeführten Liste, die `tct://kb/profile` zeigt.

### Vorlagen für den Ablageplan

Jeder Name ist eine Datei `telcontar/profiles/templates/<name>.yaml` des Pakets: Kategorien mit
`id`, `name` (`en`, `fr`, `de`) und `definition`. `taxonomy_save` mit `template` macht daraus einen
Entwurf. Mitgeliefert werden `by_process`, `by_work_package`, `by_life_domain` und `by_activity`.

## Vererbung (`extends`) {#inheritance-extends}

Ein Profil kann ein mitgeliefertes Profil erweitern. Die rohen Köpfe werden zusammengeführt, das
Elternprofil zuerst:

- ein einfacher Wert: Der Wert des Kindes gewinnt;
- eine Zuordnung: Schlüssel für Schlüssel zusammengeführt;
- eine Liste von Objekten mit einer `id` (wie `document_types`): nach `id` zusammengeführt, in der
  Reihenfolge des Elternprofils, neue Kennungen danach;
- eine Liste von Zeichenketten: die Vereinigung, das Elternprofil zuerst;
- die Texte: der des Elternprofils, dann der des Kindes.

`id`, `version` und `extends` bleiben die des Kindes. Kein Schlüssel entfernt ein geerbtes Element.
Der zusammengeführte Kopf wird erneut geprüft und braucht mindestens einen Dokumenttyp.

`extends` nennt nur eine mitgelieferte Kennung, nie `local`. Die Kette hat keinen Zyklus und ist
höchstens 8 tief.

## Mitgelieferte Profile und Profil einer Basis

**Mitgelieferte Profile** liegen im Paket (`telcontar/profiles/*.md`). Es sind `generic` (die
Vorgabe), `is_it_project`, `personal_files` und `research_papers`. Alle vier sind eigenständig (ohne
`extends`). `tct init --profile` und `kb_init` akzeptieren nur eine mitgelieferte Kennung.

**Das Profil einer Basis** ist die Datei `.tct/profile.md` dieser Basis. Die Basis nutzt es, wenn in
ihrer `.tct/kb.toml` `profile = "local"` steht. Es unterscheidet sich so von einem mitgelieferten
Profil:

- Es gehört der Basis, und der Benutzer bearbeitet es. Der Profil-Editor der App arbeitet an dieser
  Datei, nie am zusammengeführten Profil. Nur der Benutzer darf speichern, und bei einer
  schreibgeschützten Basis wird es abgelehnt.
- Es darf mit `extends` ein mitgeliefertes Profil erweitern und nennt dann nur, was es ändert.
- Bei einer Basis mit mitgeliefertem Profil beginnt der Editor mit einem neuen Kind-Kopf,
  `{schema: 1, id: "<builtin>_local", version: 1, extends: "<builtin>"}`. Das Speichern legt
  `.tct/profile.md` an und stellt `kb.toml` auf `profile = "local"` um.
- Ein Speichern wird wie ein Laden geprüft. Eine Ablehnung schreibt nichts.
- `profile = "local"` ohne `.tct/profile.md` ist ein Fehler (`profile_validation`).

**Ein 1.x-Profil umwandeln.** `tct profile convert <file.toml>` wandelt ein TOML-Profil aus 1.x in
dieses Format um, auf der Standardausgabe oder in `--output` (nie überschrieben).

## Prüfungsfehler

Ein ungültiges Profil wird mit dem Fehlercode `profile_validation` abgelehnt. Sein `data` ist
`{profile, errors}`:

- jeder Fehler ist `{pointer, message}`; `pointer` ist ein JSON-Zeiger (RFC 6901) in den Kopf, leer
  für den ganzen Kopf oder einen fehlenden Schlüssel;
- ein YAML-Fehler (Syntax, Anker, Alias) ergänzt `line` und `column`;
- höchstens 50 Fehler werden behalten; bei einer Bezeichnung (Zeichenkette oder Zuordnung) nur der
  tiefste Zeiger.

Typische Meldungen:

| Zeiger | Meldung |
|---|---|
| (leer) | `a profile starts with a --- line` |
| (leer) | `the header is not closed by a --- line` |
| (leer) | `the header must be a YAML mapping` |
| (leer) | `the profile is larger than 1 MiB` |
| (leer), mit `line` und `column` | `anchors and aliases are not allowed` |
| (leer) | `'id' is required` (ein fehlender Pflichtschlüssel) |
| `/foo` | `Extra inputs are not permitted` (ein unbekannter Schlüssel) |
| `/fields/date/importance` | `Input should be greater than or equal to 0` |
| `/extends` | `cannot extend 'local' here` (auch ein Zyklus oder eine Kette tiefer als 8) |
| `/document_types` | `a profile needs at least one type` |

Eine unbekannte Profilkennung ist ebenfalls `profile_validation`; der Hinweis nennt die
mitgelieferten Kennungen.

## Schemadatei

Das JSON-Schema des Kopfes ist `telcontar/core/profiles/schema-v1.json`. Es wird aus `ProfileDoc`
erzeugt (`schema_text()` in `telcontar/core/profiles/model.py`), und ein Test
(`tests/core/test_profiles.py`) schlägt fehl, wenn die beiden auseinanderlaufen. Das Profilformular
der App folgt diesem Schema.
