# Référence des outils MCP

Cette page liste ce que le serveur MCP de telcontar (`tct mcp`) expose : outils, ressources, prompts
et skills. Chaque appel d'outil va à une seule commande du cœur, par le démon local ; le serveur ne
garde aucun état. La conception et les règles complètes sont dans la [spécification de la surface
MCP](../developer/v2/specs/mcp-surface.md) (en anglais).

## Règles pour tous les outils

- **Base.** La plupart des outils acceptent un `kb` facultatif : l'identifiant d'une base ou un
  chemin racine **absolu**. Sans lui, le serveur prend l'option `--kb` de `tct mcp`, sinon la base
  qui contient le dossier courant, sinon la seule base ouverte. `kb_init`, `job_status` et
  `job_cancel` ne prennent pas de `kb`.
- **Résultat.** Chaque outil déclare un schéma de sortie et renvoie un contenu structuré. La partie
  texte contient une courte ligne de résumé, puis le même résultat en JSON.
- **Annotations.** Ci-dessous, « lecture seule » veut dire `readOnlyHint` vrai, « écriture » veut
  dire faux, et « idempotent » veut dire `idempotentHint` vrai. Seuls `plan_apply` et
  `naming_apply` ont `destructiveHint` vrai. `openWorldHint` est toujours faux.
- **Les listes** sont paginées : renvoyez `next_cursor` (ou `offset`) pour obtenir la page suivante.
- **Tâches.** Une opération longue renvoie tout de suite un `job_id`. Suivez-la avec `job_status`.
- **Les erreurs** sont un résultat `isError` avec un contenu structuré
  `{code, message, hint, data?}`. Les codes stables sont dans la table [Error
  codes](../developer/v2/specs/mcp-surface.md#error-codes) de la spécification.
- **Aucune suppression.** Aucun outil ne supprime, ne purge ni n'annule. Un changement de fichier
  passe par un plan que l'utilisateur approuve ; un fichier retiré va à la corbeille.

## Ce que l'utilisateur seul décide

Le modèle propose ; l'utilisateur décide. Certains actes n'ont **aucun outil pour le modèle**. Une
personne les fait dans un terminal (`tct`), dans l'application (`tct app`) ou dans une vue :

- approuver, amender ou rejeter un plan (le formulaire de `plan_apply`, la vue du plan,
  l'application, `tct plan approve`) ;
- annuler un plan, restaurer depuis la corbeille, purger la corbeille (`tct undo`, `tct restore`,
  `tct purge`) ;
- approuver une politique enregistrée hors du formulaire de `policy_propose` (`tct policy approve`),
  ou révoquer une politique (`tct policy revoke`) ;
- modifier le profil de la base, les réglages et les fournisseurs de modèles (l'application).

Le cœur refuse ces commandes à un acteur MCP avec `approval_required`, sauf la révocation d'une
politique. Le serveur peut quand même transmettre la réponse de l'utilisateur à un formulaire ou à
une vue : elle approuve, amende ou rejette un plan, ou approuve une politique.

D'autres écritures augmentent la confiance. Le serveur interroge alors l'utilisateur dans un
**formulaire** (l'élicitation MCP), ou reprend les mots de l'utilisateur dans la conversation.
Chaque outil ci-dessous dit lequel des deux. Un client sans formulaires reçoit `approval_required`
pour une écriture qui en demande un. Un formulaire refusé ou annulé ne change rien. Détails (en
anglais) : [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation) et [Trust
rule](../developer/v2/specs/safety-policy.md#trust-rule).

---

## Base

### `kb_init`

Créer une base de connaissances (`.tct/`) dans un dossier existant, ou signaler la base déjà
présente. La nouvelle base est ouverte aussitôt.

- **Entrées :** `path` (absolu), `name?`, `profile?` (l'identifiant d'un profil intégré ; par défaut
  `generic`).
- **Annotations :** écriture, idempotent. Pas de `kb`.
- **Résultat :** `{kb_id, root, name, profile, schema_version, created}`.

### `kb_scan`

Rafraîchir l'inventaire : fichiers nouveaux, modifiés, déplacés et manquants. Si un scan est déjà en
cours, la réponse est `job_running`, avec son `job_id`.

- **Entrées :** `kb?`.
- **Annotations :** écriture, idempotent. Une tâche.
- **Résultat :** `{job_id}`.

### `kb_status`

État de la base, à la manière de Git : nombres, dernier scan, tâches en cours, fiabilité et étapes
suivantes. À appeler en premier.

- **Entrées :** `kb?`, `path?` (un dossier), `state?` (une liste), `type?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :**
  `{v, kb, filters, last_scan, jobs, documents, files, knowledge, reliability, suggestions, readme, readme_hint}`.

### `kb_dashboard`

Montrer à l'utilisateur le tableau de bord de la base, comme une page (vue `ui://tct/dashboard`).
Seulement quand l'utilisateur demande à voir la base ; pour les réponses du modèle lui-même, l'outil
est `kb_status`.

- **Entrées :** `kb?`.
- **Annotations :** lecture seule, idempotent. Ouvre une vue.
- **Résultat :** comme `kb_status`.
- **Spécification (en anglais) :** [MCP Apps](../developer/v2/specs/mcp-surface.md#mcp-apps).

### `kb_read`

Lire une vue de la base. C'est la première façon de la lire, car la plupart des clients ne montrent
aucune ressource au modèle ; la ressource `tct://kb/<view>` est l'autre. L'état et l'historique ont leurs propres outils, `kb_status` et
`kb_log`.

- **Entrées :** `view` (`profile`, `taxonomy`, `readme`, `glossary`, `memory`, `check` ou `policy`),
  `kb?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{view, content}` ; `content` est le JSON de la [ressource](#resources).

### `profile_draft`

Préparer le profil de la base sans l'écrire. Sans `header`, l'outil donne le fichier de profil
propre à la base (ou un nouvel en-tête qui étend le profil intégré) et le schéma d'un en-tête. Avec
`header`, il fait les contrôles d'un enregistrement. Seul l'utilisateur enregistre un profil, dans
l'application : Réglages, « Modifier le profil de cette base ». `kb_read` avec la vue `profile`
donne plutôt le profil fusionné, parties héritées comprises.

- **Entrées :** `header?` (l'en-tête YAML, comme un objet), `body?` (consignes en Markdown), `kb?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{file}` (`profile`, `header`, `body`, `digest`, `builtins`, `json_schema`) ou
  `{check: {valid, errors, document_types}}`. Chaque erreur a un `pointer` (l'endroit dans
  l'en-tête) et un `message`. Un profil interdit par la politique de la machine donne l'erreur
  `policy_locked`.
- **Spécification (en anglais) :** [Profiles](../developer/v2/specs/profiles.md).

### `kb_log`

L'historique de la base, du plus récent au plus ancien, paginé.

- **Entrées :** `kb?`, `since?`, `until?`, `kinds?`, `limit?`, `cursor?`, `order?` (`asc` ou
  `desc`).
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{events, next_cursor}`.

### `kb_duplicates`

Les groupes de fichiers identiques (mêmes octets) du dernier scan. Chaque groupe nomme la copie à
garder (`canonical`) et les autres copies, qu'un plan de nettoyage peut envoyer à la corbeille.

- **Entrées :** `kb?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{groups, files, extra}` ; `extra` compte les copies en plus des copies canoniques.

## Documents

### `doc_list`

Les documents avec leur état et leur niveau de connaissance, filtrés et paginés.

- **Entrées :** `kb?`, `state?` (une liste), `level?`, `path_prefix?`, `limit?`, `cursor?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{items, next_cursor}`.

### `doc_get`

Un document, par son identifiant ou son chemin relatif à la base : état, historique, versions, et
champs avec leur provenance.

- **Entrées :** `doc`, `kb?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :** la fiche du document (`doc_id`, `path`, `state`, `content_id`, `level`, `fields`,
  …).

### `doc_text`

Le texte d'un document, en fragments entiers, une page à la fois. Lisez jusqu'à ce que `next_cursor`
soit nul. Pour un client MCP, chaque appel passe les contrôles d'envoi et de sensibilité et
s'inscrit au journal des envois ; un refus est `egress_blocked`.

- **Entrées :** `doc`, `kb?`, `fragments?` (identifiants ou repères de fragments), `cursor?`,
  `max_chars?` (1 000 à 200 000 ; par défaut 40 000).
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{doc_id, uri, content_id, chars, fragment_count, fragments, next_cursor, scanned_pages}`. `uri`
  est l'adresse `file://` du fichier, pour y faire un lien depuis une réponse. `scanned_pages` : pages lues
  dans une image, où un mot peut être faux. Un long scan répond `job_running` tant qu'il reste des pages :
  redemandez.
- **Spécification (en anglais) :** [Rules for every
  tool](../developer/v2/specs/mcp-surface.md#rules-for-every-tool).

### `doc_image`

Une page d'un PDF, ou d'un fichier PNG, JPEG ou TIFF, en image JPEG, pour un modèle qui voit : un dessin,
un graphique, un tableau, ou un scan dont le texte est douteux. Les images placées dans un fichier Office ne
sont pas données.

- **Entrées :** `doc`, `page?` (à partir de 1 ; par défaut 1), `kb?`.
- **Annotations :** lecture seule, idempotent.
- **Contrôles :** ceux de `doc_text`, et chaque appel s'inscrit au journal des envois. Une image ne peut pas
  être masquée : quand une règle de sensibilité masque ou bloque des données personnelles, la reconnaissance
  de texte de cette machine lit d'abord l'image. L'image est refusée (`egress_blocked`) si elle montre de
  telles données (`pii:<class>`) ou si elle ne peut pas être contrôlée (`pii_unchecked` : un modèle n'est
  pas installé). Ce contrôle ne voit ni un visage, ni une signature, ni une écriture manuscrite.
- **Résultat :** l'image, et `{doc_id, uri, content_id, page, pages, mime, width, height}`.
- **Spécification (en anglais) :** [Rules for every
  tool](../developer/v2/specs/mcp-surface.md#rules-for-every-tool).

### `doc_set_metadata`

Écrire des champs du profil pour un document. Chaque valeur porte une source, une confiance de 0 à
1, un producteur, et une preuve (un fragment et une citation) là où le profil la demande. Un champ
hors du profil est refusé, de même qu'un `type` qui n'est pas un de ses types de documents, quelle
que soit la source (l'erreur liste les identifiants valides). Une valeur lue par un modèle n'écrase
jamais une valeur écrite par l'utilisateur.

- **Entrées :** `doc`, `fields` (une table du nom d'un champ vers sa valeur), `reason?`, `kb?`.
- **Annotations :** écriture, idempotent.
- **Utilisateur :** n'envoyez `source: human` que pour une valeur que l'utilisateur vient de donner
  dans cette conversation, avec ses mots. Elle est enregistrée comme sa parole (producteur `chat`).
- **Résultat :** `{doc_id, fields}`.
- **Spécification (en anglais) :** [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation).

### `doc_set_state`

Changer l'état d'un document. `exclude` et `quarantine` diminuent la confiance : un modèle peut les
envoyer. `include`, `release` et `validate` augmentent la confiance.

- **Entrées :** `doc`, `state` (`exclude`, `quarantine`, `include`, `release` ou `validate`),
  `reason?`, `kb?`.
- **Annotations :** écriture, idempotent.
- **Utilisateur :** `include`, `release` et `validate` interrogent l'utilisateur dans un
  formulaire ; sans formulaires, ils sont refusés (`approval_required`).
- **Résultat :** `{doc_id, state, changed}`.
- **Spécification (en anglais) :** [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation).

### `note_save`

Enregistrer une note (un nouveau fichier dans `.tct/notes/`, jamais écrasé), ou ajouter une consigne
durable à la mémoire de la base (`.tct/memory.md`, lisible à `tct://kb/memory`).

- **Entrées :** `kind` (`note` ou `memory`), `text`, `name?`, `kb?`.
- **Annotations :** écriture.
- **Résultat :** `{kind, path, chars}`.

## Tâches

### `job_status`

État, progression et résultat d'une tâche. L'outil attend jusqu'à 10 secondes la fin de la tâche :
appelez-le à nouveau tant que l'état est `queued` ou `running`.

- **Entrées :** `job_id`.
- **Annotations :** lecture seule, idempotent. Pas de `kb`.
- **Résultat :**
  `{job_id, kind, kb, state, progress, result, error, created_at, started_at, ended_at}`.
- **Spécification (en anglais) :** [Jobs and
  tasks](../developer/v2/specs/mcp-surface.md#jobs-and-tasks).

### `job_cancel`

Annuler une tâche en cours. Une tâche déjà terminée reste telle quelle.

- **Entrées :** `job_id`.
- **Annotations :** écriture, idempotent. Pas de `kb`.
- **Résultat :** comme `job_status`.
- **Spécification (en anglais) :** [Jobs and
  tasks](../developer/v2/specs/mcp-surface.md#jobs-and-tasks).

## Plans

Tout changement de fichier passe par un plan : `plan_create`, `plan_add_ops`, `plan_preview`, puis
l'utilisateur approuve et `plan_apply` l'exécute. Les opérations et les états d'un plan sont dans
[Safety and policy](../developer/v2/specs/safety-policy.md#operations) (en anglais).

### `plan_create`

Commencer un plan vide. Rien ne change encore. L'utilisateur lit le titre et la justification.

- **Entrées :** `title`, `rationale` (500 caractères au plus), `taxonomy_version?`, `kb?`.
- **Annotations :** écriture.
- **Résultat :** `{plan_id, title, state, revision, op_count}`.

### `plan_add_ops`

Ajouter des opérations typées à un plan : `move`, `rename`, `mkdir`, `trash`, `quarantine`,
`archive`, `write_file`, `set_category`. Un document est nommé par son identifiant. Le plan
redevient un brouillon.

- **Entrées :** `plan_id`, `ops`, `kb?`.
- **Annotations :** écriture.
- **Résultat :** `{plan_id, title, state, revision, op_count}`.
- **Spécification (en anglais) :** [Safety and policy,
  Operations](../developer/v2/specs/safety-policy.md#operations).

### `plan_preview`

Montrer ce qu'un plan ferait et ce qu'il faut vérifier (collisions, chemins longs, mauvais noms).
Renvoie le `confirm_token` de cette révision. Quand `approval.required` est faux, le modèle appelle
`plan_apply` tout de suite. Sinon la vue du plan s'ouvre (`ui://tct/plan`), ou le résultat porte un
`view_link` pour un client sans vues, et le modèle appelle `plan_wait`.

- **Entrées :** `plan_id`, `limit?`, `kb?`.
- **Annotations :** écriture, idempotent (il enregistre l'aperçu et le jeton). Ouvre une vue.
- **Résultat :**
  `{plan_id, revision, state, confirm_token, ok, counts, changes, checks, truncated, approval, …}`.

### `plan_wait`

Juste après `plan_preview`, attendre que l'utilisateur approuve ou rejette le plan dans la vue ou
par le lien. Un appel dure 50 s pour un client avec vues, 5 minutes sinon. Si `answered` est faux :
appelez à nouveau. Une approbation dans la vue lance aussi l'application du plan (`job_id`).

- **Entrées :** `plan_id`, `kb?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{plan_id, revision, state, rejection, approved_via, job_id, answered}`.

### `plan_apply`

Appliquer un plan approuvé par l'utilisateur. Les fichiers sont déplacés, jamais effacés, et chaque
opération est journalisée. Un nouvel appel sur un plan appliqué ne change rien.

- **Entrées :** `plan_id`, `confirm_token?` (du dernier aperçu), `kb?`.
- **Annotations :** **destructif**, idempotent. Une tâche.
- **Utilisateur :** quand le plan demande une approbation, le serveur interroge l'utilisateur dans
  un formulaire. Sans formulaire, il répond `approval_required` ; un formulaire refusé répond
  `plan_not_approved`. Le `confirm_token` seul n'approuve jamais un plan.
- **Résultat :** `{plan_id, job_id, state}`.
- **Spécification (en anglais) :** [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation).

## Analyse et recherche

### `analyze`

Préparer une analyse ; aucun modèle n'est appelé ici. Sans `worklist_id`, l'outil lance une tâche
dont le résultat contient l'estimation du coût et le `worklist_id`. Avec `worklist_id`, il renvoie
le lot suivant de fragments à lire (`doc_text`) et de champs à écrire (`doc_set_metadata`). Skill :
`tct-analyse-document`.

- **Entrées :** `depth?` (`L2` ou `L3` ; par défaut `L2`), `selection?`, `worklist_id?`,
  `batch_tokens?` (par défaut 30 000), `model?`, `kb?`.
- **Annotations :** écriture (il met à jour la liste de travail). Une tâche sans `worklist_id`. Un
  texte compte comme proposé quand `doc_text` le lit, pas quand le lot est servi.
- **Résultat :** `{job_id}` ou `{batch}`.
- **Spécification (en anglais) :** [Analysis
  contract](../developer/v2/specs/mcp-surface.md#analysis-contract).

### `search`

Recherche plein texte, le meilleur d'abord : valeurs de champs, fragments, notes, concepts, entités
et unités de connaissance. Les fins de mots ne comptent pas (« contrat » trouve
« contrats »). Un résultat montre le passage autour des mots, sauf si la règle d'envoi le retient :
lisez la suite avec `doc_text`. Un résultat dont `superseded_by` est rempli, ou une unité qui n'est pas
`in_force`, appartient au passé.

- **Entrées :** `query` (1 à 500 caractères), `limit?` (par défaut 20), `mode?` (`all` ou `any`),
  `kb?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{query, hits}`.
- **Spécification (en anglais) :** [Dialogue
  tools](../developer/v2/specs/mcp-surface.md#dialogue-tools).

## Graphe de connaissances

### `graph_query`

Lire le graphe de connaissances avec une seule instruction Cypher en lecture seule (`MATCH`,
`OPTIONAL MATCH`, `WITH`, `UNWIND`, `RETURN` ; au plus 4 sauts, au plus 200 lignes). Renvoie les
lignes, le sous-graphe parcouru et les chemins.

- **Entrées :** `cypher`, `params?`, `limit?` (par défaut 200), `view?` (`paths` ou `mermaid`),
  `kb?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{engine, columns, rows, truncated, subgraph, paths, view_text}`.
- **Spécification (en anglais) :** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

### `graph_show`

Une fois par réponse tirée du graphe : montrer à l'utilisateur les nœuds cités et leurs voisins (vue
`ui://tct/subgraph`).

- **Entrées :** `ids` (identifiants de nœuds), `kb?`.
- **Annotations :** lecture seule, idempotent. Ouvre une vue.
- **Résultat :** `{seed, engine, seeds, nodes, relations, truncated}`.
- **Spécification (en anglais) :** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

### `graph_upsert`

Ajouter ou mettre à jour des concepts, des personnes, des organisations, des événements et des
relations, chacun avec source, confiance, producteur et preuve. Un nœud qui a le même libellé est
mis à jour, pas dupliqué. Rien n'est effacé : une relation prend fin avec `valid_to`.

- **Entrées :** `nodes?`, `relations?`, `reason?`, `kb?`.
- **Annotations :** écriture, idempotent.
- **Utilisateur :** n'envoyez `validated`, `rejected`, `source: human` ou une fusion que pour ce que
  l'utilisateur vient de dire dans cette conversation. C'est enregistré comme sa parole.
- **Résultat :** `{nodes, relations}`.
- **Spécification (en anglais) :** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

### `ku_upsert`

Enregistrer des unités de connaissance : des énoncés atomiques (une décision, une définition, une
exigence, …) avec le fragment, une citation, la source, le producteur et la confiance. `replaces`
marque une unité plus ancienne comme remplacée. Deux unités qui se contredisent sont déclarées dans
`contradictions`.

- **Entrées :** `units?`, `contradictions?`, `reason?`, `kb?`.
- **Annotations :** écriture, idempotent.
- **Utilisateur :** un modèle ne valide jamais une unité. Seul l'utilisateur tranche une
  contradiction (`contradiction_resolve` ou `tct contradictions resolve`).
- **Résultat :** `{units, contradictions}`.
- **Spécification (en anglais) :** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

## Découverte

### `discovery_sample`

Ouvrir ou reprendre la session de découverte et obtenir la prochaine série de documents à lire : un
petit échantillon varié, avec la raison de chaque choix. Une série non enregistrée est redonnée.
Skill : `tct-discover`.

- **Entrées :** `session_id?`, `kb?`.
- **Annotations :** écriture, idempotent.
- **Résultat :**
  `{session_id, round, resumed, picks, population, zones, hypotheses, stop, sheet_version, comments}` ;
  `comments` est ce que l'utilisateur demande de réécrire dans la fiche.
- **Spécification (en anglais) :** [Discovery
  tools](../developer/v2/specs/mcp-surface.md#discovery-tools).

### `discovery_save`

Enregistrer une série de découverte : les documents lus ou passés, les hypothèses et les sections de
la fiche. La fiche apparaît dans le `README.md` de la base, entre les marqueurs tct. Elle dit à une
personne ou à un agent comment se servir de la base, dans les sections `purpose`, `where_to_find`,
`reference_documents`, `naming`, `careful`, `key_concepts` et `main_actors` ; une section sans texte
n'y figure pas. `close` termine la session et ne confirme rien.

- **Entrées :** `session_id`, `read?`, `skipped?`, `hypotheses?`, `sections?`, `close?`, `reason?`,
  `kb?`.
- **Annotations :** écriture, idempotent.
- **Utilisateur :** n'envoyez `confirmed` que pour un élément que l'utilisateur vient de confirmer
  dans cette conversation. Une hypothèse n'écrase jamais une section confirmée.
- **Résultat :**
  `{session_id, round, read, skipped, hypotheses, sections, dropped, replaced_comments, readme, readme_hint, sheet_version, stop}`.
- **Spécification (en anglais) :** [Discovery
  tools](../developer/v2/specs/mcp-surface.md#discovery-tools).

### `sheet_review`

Une fois la fiche écrite : ouvrir la fiche d'identité (`ui://tct/review`), où l'utilisateur accepte
chaque section ou dit ce qu'il faut réécrire.

- **Entrées :** `kb?`.
- **Annotations :** lecture seule, idempotent. Ouvre une vue.
- **Résultat :** `{text, version, sections, readme, pending_edits}` ; une section peut porter un
  `comment`.
- **Spécification (en anglais) :** [Discovery
  tools](../developer/v2/specs/mcp-surface.md#discovery-tools).

## Plan de classement, placement et politique

### `taxonomy_save`

Écrire tout le plan de classement (catégories, règles, nommage), ou commencer un brouillon à partir
d'un `template` du profil. Une version validée n'est jamais réécrite : un changement crée le
brouillon suivant. Ouvre la vue du plan de classement (`ui://tct/taxonomy`).

- **Entrées :** `version?` (à lire dans `tct://kb/taxonomy`), `taxonomy?`, `template?`, `status?`
  (`draft` ou `validated`), `reason?`, `kb?`.
- **Annotations :** écriture, idempotent. Ouvre une vue.
- **Utilisateur :** une validation interroge l'utilisateur dans un formulaire. Elle met aussi en
  vigueur une politique pour cette version (`policy` dans le résultat).
- **Résultat :** `{version, status, created, changed, file, summary, warnings, policy}`.
- **Spécification (en anglais) :** [Taxonomy
  tools](../developer/v2/specs/mcp-surface.md#taxonomy-tools).

### `placement_suggest`

Proposer une catégorie du plan de classement pour chaque document ; rien ne bouge. Sans `run_id`,
l'outil lance une tâche dont le résultat contient le `run_id`. Avec `run_id`, il renvoie une page
des propositions.

- **Entrées :** `run_id?`, `selection?`, `taxonomy_version?`, `undecided_only?`, `offset?`, `limit?`
  (par défaut 100), `kb?`.
- **Annotations :** écriture, idempotent. Une tâche sans `run_id`.
- **Résultat :** `{job_id}` ou `{page}`.
- **Spécification (en anglais) :** [Placement
  tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `placement_set`

Enregistrer la catégorie de documents (les catégories de `tct://kb/taxonomy`), avec une confiance
honnête. Un placement confirmé n'est jamais remplacé.

- **Entrées :** `placements`, `source?` (`model` ou `human`), `run_id?`, `model?`, `kb?`.
- **Annotations :** écriture, idempotent.
- **Utilisateur :** n'envoyez `source: human` que pour un choix que l'utilisateur vient de faire
  dans cette conversation. Il est enregistré comme sa parole.
- **Résultat :** `{written, unchanged, dropped}`.
- **Spécification (en anglais) :** [Placement
  tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `placement_review`

Quand le dernier lot d'un passage est enregistré : ouvrir la revue (`ui://tct/review`), où
l'utilisateur confirme les propositions ou les change. Un seul appel par passage, puis
`placement_plan`.

- **Entrées :** `run_id`, `offset?`, `limit?` (de 1 à 200 ; par défaut 50), `kb?`.
- **Annotations :** lecture seule, idempotent. Ouvre une vue.
- **Résultat :** `{batch_id, kind, total, rows, options}`, les moins sûres d'abord.
- **Spécification (en anglais) :** [Placement
  tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `placement_plan`

Préparer le plan d'un classement (le plus récent par défaut) : dossiers, déplacements et catégories
des documents décidés, et leurs nouveaux noms quand une convention de nommage approuvée est en vigueur et
que les champs du nom sont sûrs. Rien ne change : montrez-le avec `plan_preview`. Si `remaining` dépasse 0 :
appelez à nouveau après l'application de ce plan.

- **Entrées :** `rationale`, `run_id?`, `kb?`.
- **Annotations :** écriture.
- **Résultat :** `{plan_id, title, state, revision, op_count, remaining, unsure}`.
- **Spécification (en anglais) :** [Placement
  tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `policy_propose`

Proposer les opérations qui peuvent s'exécuter sans interroger l'utilisateur (mode d'approbation
`policy`). Le plan de classement que nomme la politique doit être validé. Une proposition refusée est
gardée et ne change rien.

- **Entrées :** `policy`, `rationale` (1 à 500 caractères), `kb?`. `policy` a un `structure`, un
  `naming`, ou les deux. Sans `structure`, seul le nommage change : toute autre règle envoyée est
  écartée, et les règles en vigueur restent.
- **Annotations :** écriture, idempotent. Ouvre la vue de la politique (`ui://tct/plan`).
- **Utilisateur :** le serveur interroge l'utilisateur dans un formulaire. Sans formulaire,
  `approval` vaut `not_asked` ; l'utilisateur peut lancer `tct policy approve`. Avec `naming` sans
  `structure`, le formulaire montre combien de documents sont renommés, jusqu'à trois noms avant et
  après, et combien gardent leur nom ; dès que l'utilisateur approuve, les renommages partent aussitôt.
- **Résultat :** `{version, digest, status, created, approval, examples, to_rename, left_aside, renamed}`.
  Avec un `naming` : quelques documents et le nom que chacun aurait, combien seraient renommés, et combien
  gardent un autre nom, par raison. `renamed`, après une telle approbation dans le formulaire : `renames`,
  `left_aside`, `least_sure`, `plan_id`, `approval_required` et `job_id`. Avec `approval_required`, le
  plan attend.
- **Spécification (en anglais) :** [Policy tool](../developer/v2/specs/mcp-surface.md#policy-tool).

### `naming_apply`

Renommer tous les documents de la base qui ne suivent pas la convention de nommage approuvée par
l'utilisateur. Les documents dont un champ manque ou n'est pas assez sûr gardent leur nom.

- **Entrées :** `kb?`.
- **Annotations :** écriture, destructif, idempotent.
- **Utilisateur :** aucune question : l'approbation de la convention est la décision. Quand le mode
  d'approbation de l'utilisateur ou de la base demande un accord pour chaque plan, `approval_required`
  est vrai et le plan attend : `plan_preview`, puis `plan_apply`. Sans convention approuvée, l'outil
  refuse (`no_naming_convention`).
- **Résultat :** `{pattern, version, renames, left_aside, remaining, least_sure, plan_id,
  approval_required, state, job_id}`. Suivre `job_id` avec `job_status`. L'utilisateur peut annuler les
  renommages.
- **Spécification (en anglais) :** [Policy tool](../developer/v2/specs/mcp-surface.md#policy-tool).

## Lots et registres

### `bundle_candidates`

Regrouper les documents qui sont peut-être des copies ou des versions les uns des autres, ou qui
parlent d'un même sujet. Rien n'est enregistré comme un fait. Sans `run_id`, l'outil lance une
tâche ; avec `run_id`, il renvoie une page de groupes, les plus sûrs d'abord.

- **Entrées :** `run_id?`, `selection?`, `offset?`, `limit?` (par défaut 50), `kb?`.
- **Annotations :** écriture, idempotent. Une tâche sans `run_id`.
- **Résultat :** `{job_id}` ou `{page}`.
- **Spécification (en anglais) :** [Bundle candidates and
  registers](../developer/v2/specs/mcp-surface.md#bundle-candidates-and-registers).

### `bundle_upsert`

Enregistrer les documents qui portent sur un même sujet : le rôle de chacun (`canonical`,
`complementary`, `superseded`, `duplicate`) et leurs relations, avec des citations comme preuves.
Ouvre la vue du lot (`ui://tct/bundle`).

- **Entrées :** `bundle_id?`, `subject?`, `synthesis?`, `members?`, `relations?`, `status?`
  (`proposed`, `validated` ou `rejected`), `source?`, `producer?`, `confidence?`, `reason?`, `kb?`.
- **Annotations :** écriture, idempotent. Ouvre une vue.
- **Utilisateur :** `validated`, `rejected` ou `source: human` interrogent l'utilisateur dans un
  formulaire.
- **Résultat :** `{bundle_id, created, changed, status, relations}`.
- **Spécification (en anglais) :** [Bundle
  tools](../developer/v2/specs/mcp-surface.md#bundle-tools).

### `bundle_review`

Une fois les lots proposés : ouvrir la revue groupée (`ui://tct/review`), où l'utilisateur les
valide en un geste. Les plus sûrs viennent en premier.

- **Entrées :** `offset?`, `limit?` (1 à 200 ; par défaut 50), `kb?`.
- **Annotations :** lecture seule, idempotent. Ouvre une vue.
- **Résultat :** `{batch_id, kind, total, rows, options}`.
- **Spécification (en anglais) :** [Bundle
  tools](../developer/v2/specs/mcp-surface.md#bundle-tools).

### `contradiction_resolve`

Enregistrer la décision de l'utilisateur sur une contradiction : l'unité qui reste (`winner`), ou
les deux. À appeler seulement après la décision de l'utilisateur.

- **Entrées :** `id`, `outcome` (`winner` ou `both_valid`), `justification`, `winner?`, `kb?`.
- **Annotations :** écriture, idempotent.
- **Utilisateur :** interroge toujours l'utilisateur dans un formulaire.
- **Résultat :** `{id, outcome, winner, changed}`.
- **Spécification (en anglais) :** [Bundle
  tools](../developer/v2/specs/mcp-surface.md#bundle-tools).

### `kb_export`

Écrire des registres construits à partir des enregistrements : journal des décisions, glossaire,
annuaire des acteurs, chronologie (par défaut), index ou manifeste. Ils vont dans
`.tct/notes/registers/` ; un fichier modifié à la main reste tel quel. Avec `folder`, le résultat
est un plan que l'utilisateur doit approuver. Avec `refresh`, seuls les registres déjà écrits sont
complétés : `added` compte les lignes qui manquaient à chacun ; un registre `edited`, ou `outdated` dans un
dossier de la base, est laissé à l'utilisateur.

- **Entrées :** `registers?`, `folder?`, `refresh?`, `rationale?`, `kb?`.
- **Annotations :** écriture, idempotent.
- **Résultat :** `{files, plan_id}`.
- **Spécification (en anglais) :** [Bundle candidates and
  registers](../developer/v2/specs/mcp-surface.md#bundle-candidates-and-registers).

## Capitalisation

### `capitalise_list`

Les documents à évaluer, avec ce que les enregistrements disent de chacun : unités de connaissance
durables, décisions en vigueur, copies, successeur, et ce que le modèle a déjà proposé.

- **Entrées :** `selection?`, `pending_only?`, `offset?`, `limit?` (par défaut 100), `kb?`.
- **Annotations :** lecture seule, idempotent.
- **Résultat :** `{total, rows}`.
- **Spécification (en anglais) :** [Capitalisation
  tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

### `capitalise_set`

Dire ce que chaque document vaut encore (de 0 à 1), et pourquoi en une phrase. Le serveur en déduit
la disposition : `reference`, `useful`, `contextual` ou `no_value`. Un document qui porte une
décision en vigueur ne devient jamais `no_value`. Rien ne bouge.

Le modèle se pose ces questions dans l'ordre et s'arrête au premier oui. Le document sera-t-il
rouvert, ou prouve-t-il un engagement ou une décision (garder, environ 0,9 ou 0,6) ? Sa phase est-elle
finie et son résultat noté ailleurs, avec des détails qui n'existent nulle part ailleurs (archiver,
environ 0,35) ? Ne contient-il rien qui lui soit propre (corbeille, environ 0,05) ?

- **Entrées :** `items`, `model?`, `kb?`.
- **Annotations :** écriture, idempotent.
- **Utilisateur :** l'utilisateur décide dans la vue qu'ouvre `capitalise_review`.
- **Résultat :** `{written, unchanged, guarded, dropped}`.
- **Spécification (en anglais) :** [Capitalisation
  tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

### `capitalise_review`

Quand le dernier lot est enregistré : ouvrir la revue (`ui://tct/review`), où l'utilisateur décide
ce que vaut chaque document. Un seul appel, puis `capitalise_plan`.

- **Entrées :** `offset?`, `limit?` (de 1 à 200 ; par défaut 50), `kb?`.
- **Annotations :** lecture seule, idempotent. Ouvre une vue.
- **Résultat :** `{batch_id, kind, total, rows, options}`.
- **Spécification (en anglais) :** [Capitalisation
  tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

### `capitalise_plan`

Préparer le plan des choix validés par l'utilisateur : archiver ce qui n'est que du contexte, mettre
à la corbeille ce qui n'a pas de valeur. Rien ne change : montrez-le avec `plan_preview`.

- **Entrées :** `rationale`, `kb?`.
- **Annotations :** écriture.
- **Résultat :** `{plan_id, title, state, revision, op_count, remaining, guarded}`.
- **Spécification (en anglais) :** [Capitalisation
  tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

---

## Outils réservés aux vues (`view_*`)

`view_plan`, `view_taxonomy`, `view_review`, `view_bundle`, `view_subgraph` et `view_dashboard`
servent les vues MCP Apps, pas le modèle. Chacun prend `(view, id, action?, args?, token?, kb?)` et
va à la commande `view.act` du cœur. Leur `visibility` est `["app"]`, et le serveur les retire de
`tools/list` pour un client sans MCP Apps. L'`action` `load` (par défaut) renvoie les données de la
vue et ne demande pas de jeton. Toute autre action demande le jeton de la vue. Voir [MCP
Apps](../developer/v2/specs/mcp-surface.md#mcp-apps) (en anglais).

## Ressources {#resources}

Toutes les ressources renvoient du JSON pour la base par défaut. Un client qui ne peut pas les lire
appelle `kb_read` (ou `kb_status`, `kb_log`, `doc_get`, `doc_text` et `job_status`). `{doc}` est
l'identifiant d'un document ou un chemin relatif à la base.

| URI | Contenu |
|---|---|
| `tct://kb/status` | L'état de la base, comme `kb_status`. Abonnement possible : une notification quand une tâche se termine ou quand la surveillance voit un changement sur le disque. |
| `tct://kb/log` | L'historique récent. |
| `tct://kb/memory` | La mémoire de la base (`.tct/memory.md`) : `{text, chars}`. |
| `tct://kb/profile` | La vue du profil : types de documents, champs à produire, types de concepts, rôles, types d'unités de connaissance, texte de consigne. |
| `tct://kb/glossary` | Les concepts validés et leurs alias. |
| `tct://kb/readme` | La fiche d'identité de la base. |
| `tct://kb/taxonomy` | La dernière version du plan de classement, avec le nombre de documents et les écarts avec le disque. |
| `tct://kb/policy` | Le mode d'approbation, la politique en vigueur (sinon la plus récente) et les versions. |
| `tct://kb/check` | Le bilan de santé : un constat par sorte. |
| `tct://doc/{doc}` | La fiche d'un document, comme `doc_get`. |
| `tct://doc/{doc}/text` | Le texte extrait, comme `doc_text` (contrôlé par la politique). |
| `tct://concept/{concept}` | Un concept ; un concept fusionné répond avec celui où il a été fusionné. |
| `tct://bundle/{bundle_id}` | Un lot. |
| `tct://job/{job_id}` | Une tâche, comme `job_status`. |
| `ui://tct/plan`, `ui://tct/taxonomy`, `ui://tct/review`, `ui://tct/bundle`, `ui://tct/subgraph`, `ui://tct/dashboard` | Les vues MCP Apps. |

Détails (en anglais) : [Resources](../developer/v2/specs/mcp-surface.md#resources-tct).

## Prompts

Les identifiants des prompts sont en anglais et ne changent pas d'une langue à l'autre. Le titre, la
description et le texte existent en anglais, français et allemand. La langue est choisie au
démarrage du serveur : `tct mcp --lang`, sinon `lang` dans le `.tct/kb.toml` de la base, sinon
`language` dans la configuration de l'utilisateur, sinon l'anglais. Chaque prompt accepte un
argument facultatif `instructions`.

| Id | Titre (en / fr / de) | Skill |
|---|---|---|
| `discover` | Discover the knowledge base / Découvrir la base / Wissensbasis erkunden | `tct-discover` |
| `ask` | Ask the knowledge base / Interroger la base / Wissensbasis befragen | `tct-dialogue` |
| `taxonomy` | Build a classification plan / Construire un plan de classement / Ablageplan erstellen | `tct-taxonomy` |
| `ventilate` | File new documents / Ventiler les nouveaux fichiers / Neue Dateien einordnen | `tct-ventilate` |
| `bundles` | Group related documents / Constituer des bundles / Dokumente bündeln | `tct-bundles` |
| `capitalise` | Capitalise knowledge / Capitaliser / Wissen sichern | `tct-capitalise` |
| `check` | Health check / Bilan de santé / Gesundheitscheck | `tct-check` |
| `profile` | Prepare a profile / Préparer un profil / Ein Profil vorbereiten | `tct-profile` |

`ask` prend aussi `question`. Détails (en anglais) :
[Prompts](../developer/v2/specs/mcp-surface.md#prompts).

## Skills

Les skills sont livrées dans le paquet (`telcontar/plugin/skills/`, au format Agent Skills).
`tct install` les copie dans les assistants qui ont un dossier de skills. Un test vérifie que chaque
skill ne nomme que des outils qui existent.

| Skill | Parcours |
|---|---|
| `tct-analyse-document` | Analyser des documents : les champs du profil, à la profondeur `L2` ou `L3`. |
| `tct-discover` | Découvrir de quoi parle une base à partir d'un petit échantillon ; écrire sa fiche d'identité. |
| `tct-dialogue` | Répondre à une question à partir du graphe et des passages, avec les sources. |
| `tct-taxonomy` | Construire le plan de classement avec l'utilisateur, puis proposer où va chaque document. |
| `tct-ventilate` | Ranger les documents dans le plan de classement. |
| `tct-bundles` | Rassembler les documents d'un même sujet ; faire apparaître versions, copies et contradictions. |
| `tct-capitalise` | Dire ce que chaque document vaut encore, garder sa connaissance, écarter le reste. |
| `tct-check` | Bilan de santé : doublons, anciennes versions, contradictions, rangement, noms. |
| `tct-profile` | Préparer un profil adapté à la base ; l'utilisateur l'enregistre dans l'application. |
| `tct-help` | Dire où se trouve une action, dans l'application ou dans un terminal. |
