# Accord et règles

Tout changement de votre dossier est un [plan](how-it-works.md#plans). Cette page dit quand un plan vous attend,
comment vous l'approuvez, et comment des **règles** laissent passer seuls les rangements que vous acceptez. Tout ce qui
s'exécute est noté au journal, ne supprime rien, et se reprend avec `tct undo`.

## Modes d'accord

| Mode | Les plans qui vous attendent |
|---|---|
| `always` | tous |
| `destructive_only` | ceux qui ont un `move`, `rename`, `trash`, `archive` ou `quarantine` ; un plan fait seulement de `mkdir`, `write_file` et `set_category` s'exécute |
| `policy` (par défaut) | ceux qui ne suivent pas les règles en vigueur ; sans règles en vigueur, tous |
| `never` | aucun (toujours notés au journal, toujours sans suppression) |

Choisissez le mode dans l'application (**Réglages → Votre accord**), ou dans votre `config.toml` :

```toml
[approval]
mode = "policy"
```

Du plus strict au moins strict : `always` > `destructive_only` > `policy` > `never`. Une base peut demander un mode plus
strict dans son `.tct/kb.toml` (`approval_mode = "always"`), jamais plus souple : un dossier partagé par un collègue ne
peut pas couper votre protection. Un administrateur peut imposer un minimum
([Déploiement en entreprise](enterprise.md)). Aucune variable d'environnement et aucun outil ne change le mode.

## Approuver un plan

Quand un plan vous attend, vous l'approuvez à l'un de ces endroits. Chacun montre d'abord ce que fait le plan.

- **Un formulaire dans votre assistant.** Quand le modèle applique un plan, l'assistant montre un court formulaire : le
  nombre d'opérations de chaque sorte, les contrôles, et la raison donnée. Aucun fichier n'est effacé, et le plan peut
  être annulé.
- **La page du plan** : dans un assistant qui montre les MCP Apps, ou dans l'écran **Plans** de l'application. Elle liste
  les changements, les contrôles et les dossiers avant et après. Vous pouvez **approuver**, **modifier** (retirer des
  opérations, ou envoyer un document vers un autre dossier de catégorie) ou **rejeter** avec une note.
- **Le terminal :**

  ```bash
  tct plan preview <plan_id>
  tct plan approve <plan_id>    # demande votre accord ; non par défaut
  tct plan apply <plan_id>
  ```

  `tct plan approve` a besoin de vous devant un terminal. Il n'a pas d'option `--yes`.

Un assistant sans formulaires reçoit « approval required » et vous donne l'id du plan : approuvez-le dans l'application ou
avec `tct plan approve`. Un plan qui change après votre lecture doit être relu et approuvé à nouveau. Un plan rejeté ne
s'exécute dans aucun mode avant que vous le modifiiez ou l'approuviez.

Aucun outil d'IA ne peut approuver un plan seul. L'assistant intégré, lancé sans personne, refuse toute demande d'accord.

## Les règles {#the-policy}

Des **règles** (*policy*) écrivent ce que vous acceptez pour une version d'un plan de classement : où les documents peuvent
aller, quels noms ils reçoivent, ce qui peut aller à la corbeille. Un plan dont chaque opération **suit** les règles en
vigueur s'exécute sans vous demander, et s'annule entièrement. Une seule opération hors des règles fait attendre tout le
plan.

### Comment des règles entrent en vigueur

**Quand vous validez un plan de classement**, telcontar met aussi des règles en vigueur pour lui. Il le dit avant votre
confirmation.

- Si des règles sont déjà en vigueur pour une version plus ancienne, elles passent à la nouvelle.
- Sinon les **règles par défaut** s'appliquent : mettre de côté seulement les documents illisibles, aucun critère de
  corbeille, des rangements à partir d'une confiance de 0,9, et un échantillon de contrôle de 10 %.
- Si vous avez révoqué les dernières règles, valider n'en met aucune en vigueur : votre révocation l'emporte.

**D'après une proposition.** Un modèle peut proposer d'autres règles (`policy_propose`). Vous les approuvez dans le
formulaire, dans la page, ou avec `tct policy approve` (dans un terminal).

```bash
tct policy show       # le mode, et les règles en vigueur (sinon les dernières)
tct policy revoke     # plus aucune règle en vigueur : chaque plan vous attend à nouveau
```

Les règles sont des fichiers numérotés dans `.tct/policy/`. Elles sont en vigueur **sur cette machine** seulement : votre
accord est noté dans votre dossier de données, avec une empreinte des règles et du plan de classement. Un fichier de
règles modifié, ou approuvé sur une autre machine, n'est pas en vigueur ici avant votre accord.

### Ce qui suit les règles

| Opération | Suit les règles quand |
|---|---|
| `move`, `set_category` | le rangement du document dit cette catégorie, et il est assez sûr (voir plus bas) |
| `mkdir` | elle crée un dossier de catégorie du plan de classement, ou un de ses parents |
| `rename` | le nouveau nom est celui que donne le motif de nommage, d'après des champs sûrs |
| `trash` | la raison est un critère des règles que telcontar peut vérifier : une copie identique qui n'est pas celle gardée, un fichier vide, un fichier temporaire d'Office, un fichier du système (`Thumbs.db`, `desktop.ini`…) |
| `quarantine` | la raison est une extraction impossible |
| `write_file` | elle écrit sous `.tct/notes/` |
| `archive` | jamais |

**Assez sûr.** Un rangement vient d'une étape : règles de rangement, voisins, classeur local, modèle, ou vous. Il suit les
règles quand sa confiance atteint leur seuil (0,9 par défaut) et le plancher de son étape. Avant un étalonnage, les règles
de rangement et les voisins ont un plancher de 0,9 et le classeur local ne passe jamais. `tct ventilate --calibrate` mesure
chaque étape sur les rangements que vous avez choisis, et en tire son plancher.

**Échantillon de contrôle.** Pour chaque plan qui passe par les règles, telcontar liste quelques opérations à contrôler
ensuite (10 % par défaut, 3 au moins). `tct plan preview` et la trace d'accord du plan les montrent. L'échantillon ne bloque
rien.

## Les plans qui suivent vos propres décisions {#plans-that-carry-out-your-own-decisions}

Dans tous les modes sauf `always`, un plan n'a pas besoin d'un autre accord quand il ne fait que suivre des décisions déjà
prises par vous :

- mettre à la corbeille les membres `duplicate` d'un groupe que vous avez validé, ou un document que vous avez jugé sans
  valeur ;
- archiver (dans `_archive/<son dossier>`) les membres `superseded` d'un groupe que vous avez validé, ou un document que
  vous avez jugé contextuel.

Telcontar compare à nouveau chaque opération à vos décisions quand le plan s'exécute. Si le contenu d'un document a changé
depuis, le plan vous attend. Ce que dit un modèle dans la conversation ne compte jamais comme une telle décision.

## Passages sans personne

`tct ventilate` et l'entrée **Classer les nouveaux fichiers** n'approuvent jamais un plan. Avec des règles, les rangements
sûrs s'appliquent seuls et le reste vous attend dans la revue. Voir [Rangement](journeys.md#ventilation).
