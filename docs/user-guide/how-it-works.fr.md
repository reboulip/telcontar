# Comment ça marche

Telcontar gère un dossier de documents qui reste le vôtre : l'Explorateur, Office et votre outil de
synchronisation continuent d'y travailler. Telcontar ajoute une mémoire à côté des documents, et une façon de
changer le dossier que vous contrôlez.

## Les bases

Une **base** est un dossier que telcontar gère. `tct init` (ou l'assistant de configuration, ou l'application)
en crée une. Sa mémoire est le dossier `.tct/` à sa racine :

```text
<votre dossier>/
├── README.md        la fiche d'identité, dans un bloc marqué (écrite par la découverte)
├── .tctignore       exclusions facultatives, syntaxe de .gitignore
├── _archive/        documents mis de côté par la capitalisation, sous leur dossier d'origine
└── .tct/
    ├── kb.toml      identité et réglages de la base
    ├── memory.md    instructions et décisions durables, en Markdown
    ├── profile.md   facultatif : le profil propre à la base
    ├── records/     ce que telcontar sait : documents, champs, graphe, unités de connaissance
    ├── taxonomy/    les plans de classement, par version
    ├── policy/      les règles d'accord, par version
    ├── plans/       un fichier par plan
    ├── journal/     l'histoire de la base et le journal d'annulation
    ├── notes/       notes et registres exportés
    └── bin/         la corbeille
```

Ce qui est **coûteux ou décidé** (résultats d'analyse, vos validations, plans de classement, règles, journal) est
du texte dans `.tct/`. Il voyage avec le dossier quand vous le copiez ou le synchronisez. Ce qui peut être
**recalculé** (index de recherche, graphe, cache du texte) est dans votre
[dossier de données](../getting-started/configuration.md#the-data-folder), et se refait au besoin.

Telcontar n'écrit jamais dans vos documents. Leurs métadonnées sont dans `.tct/`.

## Les scans

`tct scan` fait l'inventaire. Pour chaque fichier, il note le chemin, la taille, les dates et une empreinte du
contenu. L'empreinte est l'identité du document : telcontar suit donc un fichier que vous déplacez ou renommez.
Chaque fichier a ensuite un état :

| État | Sens |
|---|---|
| `new` | vu pour la première fois |
| `unchanged` | même chemin, même contenu |
| `modified` | même chemin, nouveau contenu : une nouvelle version |
| `moved` | même contenu, autre chemin |
| `missing` | suivi, mais plus sur le disque |
| `ignored` | exclu par `.tctignore` |
| `duplicate` | même contenu à plusieurs endroits (se combine avec les autres états) |

Le service local surveille vos bases ouvertes et les scanne après un changement. `tct status` montre le
résultat ; `tct diff <date>` liste ce qui a changé depuis une date.

## Niveaux de connaissance {#knowledge-levels}

Chaque document a aussi un **niveau de connaissance** : ce que telcontar sait de lui.

| Niveau | Ce que telcontar sait | Coût |
|---|---|---|
| `L0` inventorié | chemin, taille, dates, empreinte | aucun |
| `L1` préqualifié | ce que disent le nom, le dossier et les propriétés du fichier (auteur Office, titre du PDF, dates) | aucun, local |
| `L2` survolé | type, date, titre, court résumé, d'après un extrait | bas |
| `L3` analysé | fiche complète, entités, concepts, unités de connaissance, d'après tout le texte | élevé |
| `L4` validé | les champs obligatoires confirmés par vous | votre temps |

Un scan amène chaque document à `L1` sans coût. Seuls les documents qui en ont besoin montent plus haut :
`tct analyze` prépare une analyse pour un modèle, et montre d'abord l'estimation.

**Provenance.** Chaque champ dit d'où vient sa valeur (le nom du fichier, un extrait, tout le texte, un modèle
local, vous) et à quel point elle est sûre. Un modèle n'écrase jamais une valeur que vous avez donnée : sa valeur
différente est gardée à côté, comme proposition.

**Des marques** signalent ce qui demande votre attention, à tout niveau :

| Marque | Sens |
|---|---|
| `stale` | le contenu, le profil ou le plan de classement a changé depuis la production du champ |
| `failed` | extraction ou analyse impossible (chiffré, abîmé…) |
| `excluded` | vous avez exclu le document de l'analyse |
| `quarantined` | mis de côté pour une décision ; le fichier reste à sa place |
| `trashed` | un plan a mis le fichier à la corbeille |

## Les connaissances

Au-delà des champs de chaque document, telcontar construit un **graphe de connaissances** : documents, personnes
et organisations, concepts du domaine avec leurs autres noms, et **unités de connaissance** (une décision, une
exigence, une leçon…) avec le passage d'où elles viennent. Quand deux unités ne s'accordent pas, telcontar note
une **contradiction** ; vous seul la réglez (`tct contradictions`). Un document remplacé par un autre est marqué
comme tel, et le dialogue ne le cite jamais comme actuel.

`search` (un outil MCP) trouve documents, passages, concepts, personnes et unités de connaissance dans l'index
local.

## Les plans {#plans}

Telcontar ne change votre dossier que par un **plan** : une liste d'opérations parmi `move`, `rename`, `mkdir`,
`trash`, `archive` (déplacer dans un dossier d'archives), `quarantine` (une marque seulement), `write_file` (un
nouveau fichier, jamais par-dessus un autre) et `set_category`.

1. Un modèle (ou une commande) prépare le plan.
2. L'**aperçu** le simule et le contrôle : noms en collision, chemins trop longs pour Windows ou SharePoint,
   caractères interdits, dossiers laissés vides, documents marqués.
3. Vous l'**approuvez**, sauf si votre mode ou vos règles le laissent passer
   ([Accord et règles](approval-policy.md)).
4. Telcontar l'**applique** et note chaque étape dans le journal d'annulation avant la suivante. Un plan arrêté en
   route reprend où il en était quand vous l'appliquez à nouveau.
5. Vous pouvez l'**annuler** : `tct undo`, l'écran Journal de l'application, ou la page du plan appliqué dans l'application. Les fichiers reviennent ; un nom
   pris entre-temps reçoit un numéro.

Deux règles valent pour toute opération :

- **Ne jamais écraser.** Un nom pris reçoit un numéro (`rapport (2).docx`), ou l'opération est ignorée.
- **Ne jamais supprimer.** Un fichier retiré va à la corbeille.

## La corbeille

La corbeille est `.tct/bin/`, dans la base. Les fichiers retirés par un plan vont dans `.tct/bin/<id du plan>/`,
sous leur chemin d'origine.

| Commande | Effet |
|---|---|
| `tct restore --list` | liste les lots de la corbeille |
| `tct restore <lot>` | remet un lot (ou un seul `--path`) à sa place |
| `tct purge <lot>` ou `tct purge --older-than-days 30` | supprime des lots pour de bon, après vous avoir demandé |

Quand des fichiers sont à la corbeille depuis plus de 60 jours, le **Tableau de bord** de l'application le dit.
**Vider…** vous demande confirmation, puis les supprime pour de bon. Changez le délai, ou coupez le rappel, dans
les **Réglages** de l'application. Rien n'est supprimé tout seul.

Ces deux purges, demandées par vous dans le terminal ou dans l'application, sont la seule suppression de documents
de telcontar. Aucun outil d'IA ne peut annuler, restaurer ou purger.

## Qui décide

Le modèle propose ; vous décidez. Certains actes demandent **vous**, dans un terminal, dans l'application, ou dans
un formulaire ou une page que votre assistant vous montre : approuver ou rejeter un plan, annuler, restaurer,
purger, valider un plan de classement ou des règles, valider l'état d'un document, régler une contradiction.

Un modèle peut toujours baisser la confiance (exclure un document, écrire une valeur qu'il a lue). Pour
l'augmenter (une valeur notée comme la vôtre, une validation), il lui faut votre réponse : dans un formulaire, ou
reprise de ce que vous venez de dire. L'assistant intégré, lancé sans personne, ne peut jamais le faire.

## Le service local

Un seul service local (*daemon*) sert la ligne de commande, l'application et chaque assistant. Il tient les
bases : un seul écrivain par base, donc deux clients n'écrivent jamais en même temps.

- Il démarre quand un client en a besoin et s'arrête après 15 minutes sans client ni tâche
  (`[daemon] idle_timeout`). Une fenêtre ouverte de l'application compte comme un client : l'application
  n'expire pas tant qu'elle est ouverte, et le temps de veille de l'ordinateur ne compte pas.
- Un long travail (scan, analyse, application d'un plan) est une **tâche**. Une tâche interrompue reprend quand sa
  base s'ouvre à nouveau, si elle sait reprendre (un scan le sait).
- Il n'a pas de port réseau. Les clients l'atteignent par un canal nommé (Windows) ou une socket Unix que seul
  votre compte peut ouvrir.
- L'application et les pages sont servies sur `127.0.0.1`, sur un port au hasard, avec un jeton dans le lien.

`tct daemon --status` le montre ; `tct daemon --stop` l'arrête.

## Ce que telcontar écrit pour vous

| Résultat | Où | Par |
|---|---|---|
| Fiche d'identité | `README.md` à la racine, dans un bloc marqué | la découverte |
| Notes | `.tct/notes/<nom>.md` | le dialogue, à votre demande |
| Mémoire | `.tct/memory.md` (ajouts seulement) | les instructions durables que vous donnez |
| Registres : décisions, glossaire, acteurs, chronologie, `INDEX.md`, `manifest.json` | `.tct/notes/registers/`, ou un dossier de la base par un plan | `tct export` |

Un export n'écrase jamais un fichier que vous avez modifié : telcontar le signale comme `edited` et n'y touche pas.

## L'assistant intégré {#the-built-in-runtime}

Si vous n'avez pas d'assistant d'IA, telcontar a le sien : un agent qui tourne dans le service local, avec votre
service de modèle et votre clé. Il ne voit que les outils de telcontar (ni terminal, ni accès aux fichiers) et n'a
pas plus de droits qu'un autre.

- L'écran **Conversations** de l'application parle avec lui, pour tous les parcours. Il garde vos conversations sur cet
  ordinateur : vous pouvez en reprendre une.
- `tct analyze --run` et `tct ventilate --llm` le lancent sans dialogue, un document à la fois. Ils montrent
  l'estimation et demandent d'abord (`--yes` pour une tâche planifiée). Un passage s'arrête à deux fois
  l'estimation, ou au `cap_tokens` de la base.
- Quand votre service de modèle limite le débit, telcontar attend et réessaie (jusqu'à cinq minutes pour une
  requête), et l'application le dit ; vous pouvez appuyer sur **Arrêter**. Si la limite dure, reprenez plus
  tard : dans une conversation, dites « continue » ; pour une analyse, relancez-la.
