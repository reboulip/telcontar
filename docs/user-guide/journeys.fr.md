# Parcours

Un **parcours** est un travail que vous faites avec une base : la comprendre, l'interroger, la ranger, la nettoyer.
Chaque parcours a un **prompt** (pour le lancer), une **compétence** (*skill*, la marche que le modèle suit) et des
**outils** (pour agir). Vous pouvez en lancer un :

- dans votre assistant d'IA : demandez avec vos mots, ou lancez son prompt (dans Claude Code, une commande comme
  `/mcp__telcontar__discover`) ;
- dans l'application : **Conversations** (ou un parcours sur le **Tableau de bord**), choisissez le parcours, puis **Envoyer** (avec l'assistant intégré). Vous pouvez
  ajouter vos mots ; seule une question en a besoin. Ctrl+Entrée (Cmd+Entrée sur un Mac) envoie aussi ;
- pour certains, depuis la ligne de commande ou le clic droit de Windows.

Chaque parcours lit d'abord la fiche d'identité, l'état et la mémoire de la base. Tout changement de fichier passe
par un [plan](how-it-works.md#plans).

| Parcours | Prompt | Compétence | Ligne de commande |
|---|---|---|---|
| [Découverte](#discovery) | `discover` | `tct-discover` | `tct sample` |
| [Conversations](#dialogue) | `ask` | `tct-dialogue` | — |
| [Plan de classement](#taxonomy) | `taxonomy` | `tct-taxonomy` | `tct taxonomy show`, `tct taxonomy validate` |
| [Rangement](#ventilation) | `ventilate` | `tct-ventilate` | `tct ventilate` |
| [Regroupement](#bundles) | `bundles` | `tct-bundles` | `tct contradictions` |
| [Capitalisation](#capitalisation) | `capitalise` | `tct-capitalise` | — |
| [Doublons et bilan de santé](#duplicates-and-health-check) | `check` | `tct-check` | `tct duplicates`, `tct check` |
| [Profil](#prepare-profile) | `profile` | `tct-profile` | — |

L'analyse a sa propre compétence, `tct-analyse-document` : les autres parcours s'en servent quand un document
demande un [niveau de connaissance](how-it-works.md#knowledge-levels) plus haut. `tct analyze` la prépare.

Dans l'application, ouvrez le **Tableau de bord**, puis **Analyser les documents**. Choisissez ce qu'il faut
lire, puis **Voir l'estimation**. Rien n'est envoyé avant que vous appuyiez sur **Lancer**. L'analyse
s'arrête d'elle-même au double de l'estimation, et continue si vous quittez la page.

---

## Découverte {#discovery}

**But :** savoir de quoi parle un dossier inconnu, en lisant le moins possible.

1. Telcontar fait l'état des lieux sans modèle : dossiers, types, périodes, doublons, propriétés (`tct stats`).
2. Le modèle propose une première image : thème, but, période, acteurs, rôle de chaque zone.
3. Vous confirmez, corrigez ou orientez.
4. Telcontar choisit un échantillon raisonné : un document par zone, des documents pivots, des cas à part. Par
   défaut 10 % des documents, 30 au plus par tour (`[discovery]` dans `kb.toml`).
5. Le modèle lit l'échantillon et confirme ou écarte ses hypothèses.

Les tours continuent jusqu'à ce que chaque zone ait un document lu, que les hypothèses ne changent plus et que vous
soyez d'accord. Le résultat est la **fiche d'identité** de la base, dans un bloc marqué du `README.md` à la racine.
Une session peut reprendre plus tard.

La fiche dit à une personne ou à un assistant qui ouvre le dossier comment s'en servir : à quoi il sert, où trouver
quoi, les documents de référence, les noms et le rangement, les points d'attention, les mots à connaître, les
personnes et organisations. Vous la validez partie par partie, dans la page que l'assistant ouvre ou dans
l'application, sous **Revues**, **Ce qu'est cette base** : **Accepter** une partie, ou **Commenter** ce qui est vague
ou faux. Votre commentaire n'apparaît pas dans `README.md` ; demandez à l'assistant de découvrir de nouveau la base,
et il réécrit cette partie. telcontar 2.3 ou plus ancien ne peut pas lire une base dont la fiche a ces parties.

Sous Windows, **Telcontar → Découvrir ce dossier** (clic droit) fait du dossier une base au besoin, le scanne, et
ouvre les conversations de l'application sur ce parcours.

## Conversations {#dialogue}

**But :** interroger la base avec vos mots et obtenir des réponses avec leurs sources.

Le modèle relie votre question à des concepts, des personnes et des périodes, suit le graphe de connaissances, et lit
les passages utiles. Chaque réponse cite ses documents et ses passages, et signale les doutes et les contradictions.
Un document remplacé par un plus récent n'est jamais cité comme actuel.

- Dans un assistant qui montre les MCP Apps, ou dans l'application, la réponse peut ouvrir un **sous-graphe** : les
  éléments cités et leurs voisins. Un clic ouvre la fiche ou le passage.
- À votre demande, le modèle garde une note dans `.tct/notes/`, ajoute une instruction durable à `.tct/memory.md`, ou
  note une correction (« ce document est périmé »).

## Plan de classement {#taxonomy}

**But :** construire un plan de classement avec le modèle, niveau par niveau, puis l'appliquer sans risque.

1. Des consignes, si vous voulez : la logique (processus, projet, type, période), la profondeur, les conventions.
2. Le modèle propose un premier niveau d'après ce que telcontar sait déjà, ou d'après un modèle du profil. Chaque
   catégorie a une définition, des critères, un nombre et des exemples.
3. Vous renommez, fusionnez, divisez, ajoutez ou retirez des catégories. L'écran **Classement** montre l'arbre et ses
   nombres.
4. Les catégories grandes ou mêlées reçoivent un deuxième niveau, et ainsi de suite.
5. Vous **validez** le plan de classement (dans la page, dans un formulaire, ou `tct taxonomy validate`). Cela met
   aussi ses règles en vigueur : dès lors, les rangements sûrs se font sans vous demander
   ([Accord et règles](approval-policy.md)).
6. Le modèle propose la place de chaque document. L'aperçu du plan est la simulation ; vous l'approuvez, il est
   appliqué et noté au journal.

Une catégorie est un dossier par défaut. Elle peut aussi être virtuelle : une étiquette sur le document, sans
déplacement. Les plans de classement ont des versions, dans `.tct/taxonomy/` ; `tct taxonomy show` liste les
catégories avec leurs documents.

## Rangement (ventilation) {#ventilation}

**But :** ranger dans le plan de classement des documents nouveaux ou pas encore analysés, au plus bas coût.

Un document sort à la première étape assez sûre :

| Étape | Moyen | Coût |
|---|---|---|
| 1 Règles | motifs de nom, extension, dossier, propriétés | aucun |
| 2 Voisins | noms, titres et contenus proches parmi les documents rangés | aucun, local |
| 3 Classeur local | un modèle local, un choix par niveau (à activer : `classify = "local"`) | très bas |
| 4 Modèle | un extrait, puis tout le texte, par un assistant | élevé |
| 5 Vous | la **revue par lots**, pour ce qui reste | votre temps |

```bash
tct ventilate                 # étapes locales ; applique le plan s'il n'a pas besoin de votre accord
tct ventilate --llm           # interroge aussi l'assistant intégré sur les documents indécis
tct ventilate --calibrate     # mesure chaque étape sur les rangements que vous avez choisis
```

`tct ventilate` n'approuve jamais. Avec des [règles](approval-policy.md#the-policy), un plan de rangements sûrs
s'applique seul. Sinon la commande s'arrête avec l'id du plan, et le plan vous attend. Elle affiche les opérations à
contrôler et la commande `tct undo`. Un plan contient au plus 10 000 opérations : sur une base plus grande, relancez
la commande après chaque plan.

**Les noms.** Avec une [convention de nommage](approval-policy.md#rename-by-a-convention) approuvée, le plan
renomme aussi chaque document qu'il classe, et les nouveaux qu'il ne peut pas encore classer. Un document dont un champ manque ou n'est pas sûr est classé et
garde son nom. Dans le plan, un document déplacé et renommé tient sur une ligne. Retirez-le : son
déplacement, sa catégorie et son nouveau nom sont retirés ensemble. Envoyez-le dans un autre dossier : il
garde le nouveau nom. La commande compte les deux (« 12 moves, 9 renames »). Pour toute la base, utilisez `tct rename`,
ou **Appliquer la convention de nommage** sur le tableau de bord de l'application.

**Les registres.** Ensuite, `tct ventilate` regarde les [registres](#registers) que vous avez déjà exportés et y ajoute
ce que les nouveaux documents apportent. Il nomme ceux qu'il vous laisse : ceux que vous avez modifiés, et ceux
d'un dossier de la base. Il dit aussi combien de nouveaux documents ne sont pas analysés : seule une analyse
remplit les noms et les registres.

**L'étalonnage** compare chaque étape aux rangements que vous avez choisis. Le seuil d'une étape devient la plus basse
confiance à partir de laquelle elle a raison au moins 95 fois sur 100, sur 20 cas au moins.

Avec un assistant, la revue s'ouvre une seule fois par passage, après le dernier lot de propositions. Dans
l'application, la page d'un plan appliqué a un bouton **Annuler**.

**Dans la revue**, chaque ligne a le dossier proposé déjà choisi. Cochez les lignes qui vous conviennent, ou
choisissez un autre dossier, ce qui coche aussi la ligne ; un groupe a sa propre liste pour toutes ses lignes.
Rien n'est enregistré avant le bouton du bas (**Confirmer 12 classements**). Si une proposition a changé entre
temps, la page dit combien de décisions ne sont pas enregistrées. La revue de la capitalisation et celle des
groupes fonctionnent de même.

Sous Windows, **Telcontar → Classer les nouveaux fichiers** (clic droit) scanne la base et lance les étapes locales
sur ce dossier. Quand un plan vous attend, l'application s'ouvre sur l'écran Plans.

## Regroupement {#bundles}

**But :** réunir les documents d'un même sujet, dire leurs liens, et ne garder en vue que ce qui compte.

1. Telcontar trouve des candidats sans modèle : fichiers identiques, textes presque identiques, familles de noms
   (`v1`, `v2`, `final`, dates), groupes du graphe, et unités de connaissance qui peuvent se contredire.
2. Le modèle juge chaque groupe : le sujet, et le lien de chaque paire (doublon, version, remplace, complète,
   contredit), avec des preuves.
3. Chaque membre reçoit un rôle : `canonical` (la référence), `complementary`, `superseded` ou `duplicate`.
4. Vous validez ou rejetez le groupe, changez des rôles et réglez chaque contradiction (`tct contradictions` les
   liste ; `tct contradictions resolve` en règle une).
5. Un plan suit les rôles : les doublons vont à la corbeille, les documents remplacés dans `_archive/`.

Valider, rejeter et régler sont à vous. Quand vous validez un groupe dans sa page ou dans la revue par lots, ses
fichiers sont rangés aussitôt ; la page dit combien avant le clic, et l'application propose ensuite **Annuler**. Un
fichier qu'un autre groupe garde reste à sa place. Le plan n'a
[pas besoin d'un autre accord](approval-policy.md#plans-that-carry-out-your-own-decisions), sauf en mode `always` ou si
un membre a changé depuis : il attend alors dans les plans.

Un groupe validé par un formulaire dans la conversation ne déplace rien tout seul : l'assistant fait ensuite le plan. Un
groupe validé auparavant ne bouge pas non plus tout seul : dans l'application, ouvrez **Revues**, puis **Les documents
qui vont ensemble**, appuyez sur **Comparer** sur le groupe, puis sur **Ranger les fichiers**.

## Capitalisation {#capitalisation}

**But :** décider ce que vaut encore chaque document, garder son savoir, et mettre le reste de côté.

La valeur d'un document est dans ses unités de connaissance : les décisions d'un comité peuvent survivre à sa
présentation. Le modèle les extrait, puis donne une valeur et une raison par document. Il se pose ces questions dans
l'ordre et s'arrête au premier oui :

1. Le document sera-t-il rouvert dans le travail courant, ou prouve-t-il un engagement ou une décision ? Le garder : une
   valeur d'environ 0,9 (référence) ou 0,6 (utile).
2. Sa phase est-elle finie et son résultat noté ailleurs, alors qu'il contient des détails qui n'existent nulle part
   ailleurs (un calcul, une ancienne version, un échange, des notes brutes) ? L'archiver : environ 0,35.
3. Ne contient-il rien qui lui soit propre (une copie en trop, un fichier vide, un export qu'on peut refaire) ? Le mettre
   à la corbeille : environ 0,05.

En cas de doute entre 2 et 3, il archive. Les seuils du profil changent la valeur en destination :

| Destination | Plan |
|---|---|
| référence | reste |
| utile | reste |
| contextuel | va dans `_archive/<dossier d'origine>/` ; ses unités de connaissance restent dans la base |
| sans valeur | va à la corbeille |

Vous décidez dans la **revue par lots**. Le plan n'utilise que vos choix. Un document qui porte une décision en vigueur
n'est jamais proposé pour la corbeille.

## Doublons et bilan de santé {#duplicates-and-health-check}

**Doublons.** `tct duplicates` liste les fichiers identiques, un groupe par contenu, et marque la copie à garder avec
« (keep) ». Il préfère un nom qui ne ressemble pas à une copie (« Copie de x » et « x (2) » perdent), puis le dossier
qui a le plus de documents, puis le fichier le plus ancien. Le prompt `check` prépare un plan qui met les autres copies
à la corbeille. Vous l'approuvez ; `tct undo` les ramène.

**Bilan de santé.** `tct check` (ou le prompt `check`, ou la ressource `tct://kb/check`) répond sans relire aucun
contenu. Il ne change rien.

| Constat | Se règle avec |
|---|---|
| documents dont le texte n'a pas pu être lu | [Documents à lire vous-même](#documents-to-read), dans l'application |
| doublons | `tct duplicates`, le prompt `check` |
| documents remplacés hors d'un dossier d'archives | le parcours `bundles` |
| contradictions ouvertes qui changent le document à lire | `bundles`, `tct contradictions` |
| documents hors du plan de classement | `ventilate` |
| chemins de plus de 260 caractères (ou 400 dans la base) | — |
| noms non portables, ou hors de la convention de nommage | le prompt `check` ou [`tct rename`](approval-policy.md#rename-by-a-convention), pour la convention |
| dossiers peu fiables | l'analyse (`tct analyze`) |

**Dans l'application.** Quand vous ouvrez une base, le **Tableau de bord** dit en une ligne ce que le bilan de santé a
trouvé de nouveau depuis la dernière fois, par exemple « Nouveau dans cette base : » suivi du nombre de doublons.
Cliquez sur une partie pour aller là où elle se règle. Chaque chose n'est nouvelle qu'une fois ; `tct check` liste
toujours tout. Ouvrir une base ne lance aucun scan : avant le premier scan, la ligne reste vide.

**Les noms.** L'assistant propose une convention de nommage, pas une liste de renommages. Vous voyez des
exemples, puis vous approuvez ou demandez une autre forme ; les renommages partent alors aussitôt. Voir
[Renommer selon une convention](approval-policy.md#rename-by-a-convention).

## Documents à lire vous-même {#documents-to-read}

Telcontar lit mal certains documents : un scan, un fichier protégé ou abîmé, ou un document qu'il ne connaît qu'en
partie. Dans l'application, ouvrez **Revues**, puis **Documents à lire vous-même**.

Les documents viennent un par un, d'abord ceux qui n'ont pas pu être lus, chacun avec sa raison. **Ouvrir le fichier**
l'affiche dans l'application que votre ordinateur lui associe (telcontar n'ouvre jamais un programme ni un script).
Dites ce que c'est dans les champs, puis **Enregistrer et continuer**, ou **Passer**.

Chaque champ qui montre une valeur est enregistré comme votre réponse, même ceux que telcontar a remplis : vérifiez-les
d'abord. Votre réponse passe avant ce qu'un modèle lit. Quand chaque champ marqué « nécessaire » a une valeur, le
document n'est plus dans la liste à l'ouverture suivante.

## Préparer un profil {#prepare-profile}

**But :** des types de documents et des champs adaptés à vos documents.

L'assistant lit la fiche d'identité et un petit échantillon, puis rédige un brouillon de [profil](profiles.md). Vous seul
pouvez l'enregistrer : voir [Préparer un profil avec l'assistant](profiles.md#prepare-with-assistant).

## Registres {#registers}

`tct export` écrit quatre registres d'après la mémoire de la base, sans modèle : **décisions**, **glossaire** (concepts
validés), **acteurs** et **chronologie**, plus `INDEX.md` et `manifest.json` à la demande. Ils vont dans
`.tct/notes/registers/` ; avec `--to <dossier>`, ils entrent dans la base par un plan. Un fichier que vous avez modifié
n'est jamais remplacé.
