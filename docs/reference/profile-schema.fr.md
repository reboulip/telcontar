# Référence du schéma des profils

Cette page liste chaque clé de l'en-tête d'un profil (schéma 1), avec son type, sa valeur par défaut
et son usage. Pour savoir ce qu'est un profil et comment en choisir un, lisez
[Profils](../user-guide/profiles.md). La conception est dans la [spécification des
profils](../developer/v2/specs/profiles.md) (en anglais).

## Format du fichier

Un profil est un seul fichier Markdown :

1. une ligne `---` ;
2. l'**en-tête**, en YAML ;
3. une ligne `---` ;
4. le **corps**, en Markdown : des consignes en texte libre pour le modèle.

Le modèle Pydantic `ProfileDoc` (`telcontar/core/profiles/model.py`) valide l'en-tête. Il refuse les
clés inconnues. Seuls `schema`, `id` et `version` sont obligatoires.

La ressource `tct://kb/profile` renvoie le corps sous le nom `body` : un modèle le lit donc avant
une analyse.

**Limites.** Un fichier fait au plus 1 Mio. Un BOM UTF-8 et des fins de ligne CRLF sont acceptés.
Les ancres et les alias YAML sont refusés.

## Exemple annoté

L'en-tête du profil intégré `is_it_project` (`telcontar/profiles/is_it_project.md`), abrégé : trois
de ses neuf types de documents, et les premières lignes de son modèle de synthèse.

```yaml
---
schema: 1                      # obligatoire ; toujours 1
id: is_it_project              # obligatoire ; un slug
version: 1                     # obligatoire ; pour information
label:                         # une chaîne, ou une table {en, fr, de}
  en: IS/IT project
  fr: Projet SI
  de: IT-Projekt
description: Corporate IS/IT project document corpus (PMO-flavoured).
document_types:                # les valeurs du champ `type`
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
roles:                         # les rôles des entités
- author
- mentioned
- sponsor
- chef_de_projet
- metier
- prestataire
- autre
salient_actor_cap: 5
fields:                        # les champs à produire, et leurs règles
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
    importance: 2              # facultatif : `required` vaut false par défaut
  author:
    importance: 2
domain_concept_types:          # les valeurs `concept_type` permises pour un concept
- application
- work_package
- deliverable
- governance_body
- milestone
- risk
ku_types:                      # s'ajoutent aux types communs d'unités de connaissance
- architecture_principle
- risk
capitalisation:
  durable:                     # types d'unités qui comptent comme connaissance durable
  - decision
  - architecture_principle
  - requirement
  - lesson
  - commitment
  dispositions:                # seuils : reference >= useful >= contextual
    reference: 0.75
    useful: 0.5
    contextual: 0.2
taxonomy_templates: [by_process, by_work_package]
synthesis_template: |-
  # Synthèse du projet

  ## Vue d'ensemble — objet du corpus et état d'avancement général
---
```

## Champs de l'en-tête

Un **slug** respecte `^[a-z][a-z0-9_]*$` et a au plus 64 caractères. Un **libellé** est une simple
chaîne (la même dans toutes les langues) ou une table avec les clés facultatives `en`, `fr` et `de`.
Une langue absente prend l'anglais, puis l'identifiant.

| Clé | Type | Obligatoire | Défaut | Sens |
|---|---|---|---|---|
| `schema` | entier, toujours `1` | oui | — | Le format de l'en-tête. |
| `id` | slug | oui | — | L'identifiant du profil. Un profil intégré porte le nom de son fichier (`telcontar/profiles/<id>.md`). |
| `version` | entier ≥ 1 | oui | — | Pour information. La péremption compare la version de chaque champ, pas celle-ci. |
| `label` | libellé | non | l'identifiant | Le nom affiché du profil. |
| `description` | libellé | non | aucun | Une courte description du corpus. |
| `extends` | slug | non | aucun | Un profil intégré dont on hérite. Voir [Héritage](#inheritance-extends). |
| `document_types` | liste de types de documents | non | `[]` | Le vocabulaire du champ `type`. Le profil effectif en demande au moins un. |
| `roles` | liste de chaînes | non | `[]` | Les rôles des entités, listés dans `tct://kb/profile`. |
| `salient_actor_cap` | entier ≥ 1 | non | aucun | Accepté et validé. Aucune commande ne le lit aujourd'hui. |
| `fields` | table du nom d'un champ vers sa définition | non | `{}` | Les champs à produire pour un document, avec leurs règles. |
| `source_weights` | table d'une source vers un nombre (0 à 1) | non | `{}` | Remplace le poids de fiabilité d'une source de champ. |
| `naming` | nommage | non | aucun | La convention de nommage des fichiers. |
| `domain_concept_types` | liste de chaînes | non | `[]` | Les valeurs de `concept_type` qu'un concept peut porter. Vide : aucun type de concept n'est accepté. |
| `ku_types` | liste de chaînes | non | `[]` | Les types d'unités de connaissance ajoutés aux types communs. |
| `capitalisation` | capitalisation | non | aucun | Les règles du parcours de capitalisation. |
| `expected_documents` | liste de chaînes | non | `[]` | Accepté et validé. Aucune commande ne le lit aujourd'hui. |
| `taxonomy_templates` | liste de chaînes | non | `[]` | Les modèles dont un brouillon de plan de classement peut partir. |
| `synthesis_template` | chaîne | non | aucun | Accepté et validé. Aucune commande ne le lit aujourd'hui. |

### Type de document

| Clé | Type | Obligatoire | Sens |
|---|---|---|---|
| `id` | slug | oui | La valeur du champ `type`. Unique dans le profil. |
| `label` | libellé | non | Le nom affiché (par défaut : l'identifiant). |
| `description` | libellé | non | Ce que le type couvre. |

`doc_set_metadata` refuse une valeur de `type` que le profil ne liste pas, quelle que soit la
source, `human` compris. Une valeur de `type` enregistrée que le profil ne liste pas est périmée,
avec la raison `profile_mismatch`.

### Définition d'un champ

La clé de la table `fields` est le nom du champ. `doc_set_metadata` refuse un champ que le profil ne
définit pas.

| Clé | Type | Défaut | Sens |
|---|---|---|---|
| `required` | booléen | `false` | Le niveau d'un document ne dépasse `L1` que lorsque chaque champ obligatoire a une valeur. Une analyse demande les champs obligatoires. Un champ obligatoire absent compte 0 dans la note de fiabilité ; un champ facultatif absent ne compte pas. |
| `importance` | entier ≥ 0 | `1` | Le poids du champ dans la note de fiabilité. |
| `evidence_required` | booléen | `false` | Une valeur lue dans un `excerpt` ou dans le `fulltext` demande une preuve : un fragment et une citation. |
| `version` | entier ≥ 1 | `1` | La version du sens du champ (ADR-33). Une personne l'augmente à la main quand le sens change. Les valeurs écrites sous une version plus ancienne deviennent périmées, avec la raison `profile`. Un changement d'`importance` n'a pas cet effet. |
| `label` | libellé | aucun | Le nom affiché du champ. |
| `description` | libellé | aucun | Ce que le champ contient. |

### Poids des sources

Les clés sont des sources de champs. Chaque valeur remplace le poids par défaut de cette source dans
la note de fiabilité (une valeur de 0 à 1).

| Source | Poids par défaut |
|---|---|
| `human` | 1,0 |
| `fulltext` | 0,9 |
| `embedded` | 0,8 |
| `excerpt` | 0,7 |
| `local_classifier`, `local_llm`, `migrated_1x` | 0,6 |
| `path`, `filename` | 0,4 |

### Nommage

| Clé | Type | Sens |
|---|---|---|
| `pattern` | chaîne | Un motif de nom de fichier, comme `{date:%Y-%m-%d}_{type}_{title}`. Un emplacement nomme un champ ; seul `{date:…}` prend un format, fait de `%Y`, `%m` et `%d`. |
| `max_length` | entier ≥ 1 | Le nom de fichier le plus long. |

Le bilan de santé (`tct://kb/check`) prend le nommage du profil quand ni une politique approuvée ni
une convention du plan de classement n'en donne un.

Dans un nom de fichier, `{type}` donne le libellé du type dans la langue de la base (sinon la vôtre,
sinon l'anglais). Une convention approuvée dans une version précédente garde l'id du type jusqu'à ce
que vous l'approuviez à nouveau.

### Capitalisation

| Clé | Type | Défaut | Sens |
|---|---|---|---|
| `durable` | liste de chaînes | `decision`, `definition`, `requirement`, `principle`, `lesson`, `commitment` | Les types d'unités de connaissance que `capitalise_list` compte comme durables. Une liste vide prend la valeur par défaut. |
| `dispositions` | table | `reference: 0.75`, `useful: 0.5`, `contextual: 0.2` | La valeur à partir de laquelle chaque disposition commence. Sous `contextual`, un document a `no_value`. |

`dispositions` ne prend que les clés `reference`, `useful` et `contextual`, chacune de 0 à 1. Une
clé omise prend sa valeur par défaut. L'ordre `reference` ≥ `useful` ≥ `contextual` est contrôlé,
valeurs par défaut comprises.

### Types d'unités de connaissance

Les types communs sont `decision`, `definition`, `requirement`, `principle`, `lesson`, `commitment`
et `reference_figure`. `ku_types` s'y ajoute. `ku_upsert` n'accepte qu'un type de la liste
fusionnée, que montre `tct://kb/profile`.

### Modèles de plan de classement

Chaque nom est un fichier `telcontar/profiles/templates/<name>.yaml` du paquet : des catégories avec
`id`, `name` (`en`, `fr`, `de`) et `definition`. `taxonomy_save` avec `template` en fait un
brouillon. Les modèles livrés sont `by_process`, `by_work_package`, `by_life_domain` et
`by_activity`.

## Héritage (`extends`) {#inheritance-extends}

Un profil peut étendre un profil intégré. Les en-têtes bruts sont fusionnés, le parent d'abord :

- une valeur simple : celle de l'enfant l'emporte ;
- une table : fusionnée clé par clé ;
- une liste d'objets avec un `id` (comme `document_types`) : fusionnée par `id`, dans l'ordre du
  parent, les nouveaux identifiants à la suite ;
- une liste de chaînes : la réunion, le parent d'abord ;
- les corps : celui du parent, puis celui de l'enfant.

`id`, `version` et `extends` restent ceux de l'enfant. Aucune clé ne retire un élément hérité.
L'en-tête fusionné est validé à nouveau, et il demande au moins un type de document.

`extends` ne nomme qu'un identifiant intégré, jamais `local`. La chaîne n'a pas de cycle, et sa
profondeur est d'au plus 8.

## Profils intégrés et profil propre à une base

**Les profils intégrés** sont livrés dans le paquet (`telcontar/profiles/*.md`). Ce sont `generic`
(par défaut), `is_it_project`, `personal_files` et `research_papers`. Tous les quatre sont autonomes
(sans `extends`). `tct init --profile` et `kb_init` n'acceptent qu'un identifiant intégré.

**Un profil propre à une base** est le fichier `.tct/profile.md` de cette base. La base l'utilise
quand son `.tct/kb.toml` dit `profile = "local"`. Il diffère ainsi d'un profil intégré :

- Il appartient à la base, et l'utilisateur le modifie. L'éditeur de profil de l'application
  travaille sur ce fichier, jamais sur le profil fusionné. L'enregistrement est réservé à
  l'utilisateur, et refusé sur une base en lecture seule.
- Il peut faire `extends` sur un profil intégré, et donc ne dire que ce qu'il change.
- Sur une base qui a un profil intégré, l'éditeur part d'un nouvel en-tête enfant,
  `{schema: 1, id: "<builtin>_local", version: 1, extends: "<builtin>"}`. L'enregistrement crée
  `.tct/profile.md` et passe `kb.toml` à `profile = "local"`.
- Un enregistrement est contrôlé comme un chargement. Un refus n'écrit rien.
- `profile = "local"` sans `.tct/profile.md` est une erreur (`profile_validation`).

**Convertir un profil 1.x.** `tct profile convert <file.toml>` transforme un profil TOML 1.x dans ce
format, sur la sortie standard ou dans `--output` (jamais écrasé).

## Erreurs de validation

Un profil non valide est refusé avec le code d'erreur `profile_validation`. Son `data` est
`{profile, errors}` :

- chaque erreur est `{pointer, message}` ; `pointer` est un pointeur JSON (RFC 6901) dans l'en-tête,
  vide pour l'en-tête entier ou une clé manquante ;
- une erreur YAML (syntaxe, ancre, alias) ajoute `line` et `column` ;
- au plus 50 erreurs sont gardées ; pour un libellé (une chaîne ou une table), seul le pointeur le
  plus profond est gardé.

Messages habituels :

| Pointeur | Message |
|---|---|
| (vide) | `a profile starts with a --- line` |
| (vide) | `the header is not closed by a --- line` |
| (vide) | `the header must be a YAML mapping` |
| (vide) | `the profile is larger than 1 MiB` |
| (vide), avec `line` et `column` | `anchors and aliases are not allowed` |
| (vide) | `'id' is required` (une clé obligatoire manquante) |
| `/foo` | `Extra inputs are not permitted` (une clé inconnue) |
| `/fields/date/importance` | `Input should be greater than or equal to 0` |
| `/extends` | `cannot extend 'local' here` (aussi un cycle, ou une chaîne de plus de 8) |
| `/document_types` | `a profile needs at least one type` |

Un identifiant de profil inconnu est aussi `profile_validation` ; son conseil liste les identifiants
intégrés.

## Fichier du schéma

Le schéma JSON de l'en-tête est `telcontar/core/profiles/schema-v1.json`. Il est généré à partir de
`ProfileDoc` (`schema_text()` dans `telcontar/core/profiles/model.py`), et un test
(`tests/core/test_profiles.py`) échoue si les deux s'écartent. Le formulaire de profil de
l'application suit ce schéma.
