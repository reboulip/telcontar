# Profils

Un **profil** adapte telcontar à une sorte de documents. Il dit quels types existent, quels champs chaque document doit
avoir, quels rôles jouent les personnes, quels concepts et unités de connaissance comptent, comment nommer les fichiers, et
de quels modèles de classement partir. Tout ce qui est propre à un domaine est là : le même moteur sert un dossier de
projet, des papiers de famille ou une bibliothèque de recherche.

Un profil est un fichier Markdown : un en-tête YAML (la partie structurée) et un corps Markdown (des règles en texte libre,
que le modèle lit avant d'analyser un document). Chaque clé est dans la
[référence du schéma](../reference/profile-schema.md).

## Profils fournis

| Id | Pour | Champs obligatoires | Modèles de classement |
|---|---|---|---|
| `generic` (par défaut) | tout dossier : rapports, comptes rendus, présentations, tableurs, courriers, contrats, factures, formulaires | `title`, `type`, `summary` | aucun |
| `is_it_project` | un projet informatique : décisions, comités, documents de travail, communication | `title`, `type`, `summary`, `purpose` | `by_process`, `by_work_package` |
| `personal_files` | les papiers du foyer : factures, contrats, relevés, bulletins de paie, impôts, santé | `title`, `type`, `summary`, `purpose` | `by_life_domain` |
| `research_papers` | une bibliothèque de recherche : articles, prépublications, thèses, revues, jeux de données | `title`, `type`, `summary`, `purpose` | `by_activity` |

`purpose` dit pourquoi le document est dans le dossier. Le [niveau de connaissance](how-it-works.md#knowledge-levels) d'un
document dépend des champs obligatoires de son profil.

## Choisir un profil

Choisissez-le à la création de la base :

```bash
tct init <dossier> --profile is_it_project
```

L'assistant de configuration et le formulaire **Ajouter un dossier** de l'application offrent la même liste. Un
administrateur peut la limiter ([Déploiement en entreprise](enterprise.md)).

## Adapter un profil à une base

Une base peut avoir son propre profil, `.tct/profile.md`. En général, il **étend** un profil fourni et ne dit que ce qui
change :

```markdown
---
schema: 1
id: my_project
version: 1
extends: is_it_project
document_types:
  - { id: test_report, label: { en: "Test report", fr: "Rapport de test" } }
---

## Règles

- Un rapport de test se range à la date de la campagne de test.
```

La base l'utilise quand son `.tct/kb.toml` dit `profile = "local"`.

Le plus simple est l'application : **Réglages → Modifier le profil de cette base**. Elle montre un formulaire pour
l'en-tête et une zone de texte pour le corps. Sur une base au profil fourni, enregistrer crée un `.tct/profile.md` qui
l'étend, et la base passe à ce profil. Un profil avec une erreur est refusé, avec l'endroit de chaque erreur, et rien n'est
écrit.

### Préparer un profil avec l'assistant {#prepare-with-assistant}

L'assistant peut proposer les types de documents et les champs adaptés à vos documents. Dans l'application, ouvrez
**Conversations**, choisissez **Préparer un profil**, puis **Envoyer**. Dans un autre assistant d'IA, lancez le prompt `profile`
ou demandez-le. Une découverte de la base au préalable donne un meilleur résultat.

Il lit un petit échantillon et contrôle son brouillon, mais il ne peut pas l'enregistrer. Dans l'application, cliquez sur
**Ouvrir le profil** : l'éditeur montre le brouillon. Relisez-le, puis **Enregistrer le profil** : rien ne change avant.
Dans un autre client, il vous donne le brouillon, que vous saisissez et enregistrez dans le même éditeur.

Les documents déjà analysés gardent leurs valeurs. Pour les relire avec les nouveaux types, demandez à l'assistant, ou
lancez `tct analyze --reproduce-by "*tct-analyse-document@*" --run`. Tous les champs sont refaits, au coût complet.

Le fichier est du texte simple : un assistant qui sait écrire des fichiers (Claude Code, par exemple) peut donc aussi le
modifier directement. Telcontar ne contrôle pas le texte dans ce cas : ouvrez ensuite l'éditeur de profil et enregistrez,
il montre chaque erreur et son endroit.

Le fichier du profil voyage avec le dossier, comme le reste de `.tct/`.

### Quand vous changez un champ

Chaque champ a sa propre `version`. Augmentez-la à la main quand le **sens** du champ change : les valeurs produites avec
l'ancien sens deviennent `stale`, et `tct status` les compte. Un simple changement d'importance ne rend rien périmé.

## Profils de telcontar 1.x

Les profils 1.x étaient des fichiers TOML. Pour en convertir un :

```bash
tct profile convert my_profile.toml --output profile.md
```

Les trois profils de la version 1 sont déjà convertis : ce sont `is_it_project`, `personal_files` et `research_papers`.
