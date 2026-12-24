# Démarrage rapide

Cette page vous mène d'une [installation](installation.md) neuve à un premier plan sur votre propre dossier.

Il y a trois façons d'utiliser telcontar. Elles partagent les mêmes bases : commencez avec l'une et continuez
avec une autre.

| Façon | Pour vous si | Il vous faut |
|---|---|---|
| **Votre assistant d'IA** (Claude Code, Claude Desktop, VS Code, opencode…) | vous travaillez déjà avec lui : vous demandez, il agit avec les outils de telcontar | le modèle de l'assistant |
| **L'application telcontar** | vous voulez des pages et des boutons, sans autre programme | rien pour regarder et décider ; une clé de modèle pour le dialogue |
| **La ligne de commande** | vous aimez le terminal, ou vous écrivez des scripts | rien |

## 1. Configurer

Ouvrez **Telcontar** dans le menu Démarrer de Windows, ou lancez `tct app` : la première fois, l'application
montre l'assistant de configuration. `tct setup` pose les mêmes questions dans le terminal. Vous pouvez passer
chaque étape, et recommencer plus tard (**Réglages → Relancer la configuration**).

1. **Langue** : anglais, français ou allemand.
2. **Assistants d'IA** : ceux trouvés sur cette machine. Chaque assistant choisi reçoit le serveur MCP de
   telcontar et ses compétences ([Assistants](../user-guide/runtimes.md)).
3. **Menu du clic droit** (Windows seulement) : un menu Telcontar sur les dossiers de l'Explorateur Windows
   ([Installation](installation.md#explorer-menu)).
4. **Votre modèle** de l'application : un service compatible OpenAI, un modèle et une clé. La clé va dans
   le trousseau du système, jamais dans un fichier. Passez cette étape si vous n'utilisez qu'un assistant d'IA.
5. **Modèles locaux** (facultatif) : chaque modèle avec sa taille, sa vitesse, sa qualité et sa licence
   ([Modèles locaux](../user-guide/local-inference.md)).
6. **Une première base** : un dossier et un type de documents. Une **base** est un dossier que telcontar
   connaît. L'assistant la scanne et estime le coût d'une première découverte.
7. **Vérification** : chaque assistant connecté a son entrée, les modèles locaux sont intacts, le modèle répond.

L'assistant liste chaque changement avant de le faire. Vos fichiers restent à leur place : telcontar ajoute
seulement un dossier `.tct/` à côté d'eux.

!!! tip "Vous venez de telcontar 1.x"
    Quand vous ouvrez un dossier organisé par la version 1, telcontar propose de le migrer : dites oui, et il
    reprend ce que la version 1 savait. Aucun document ne bouge et rien n'est supprimé.
    `tct migrate <dossier> --dry-run` montre d'abord le résultat. L'assistant de configuration part aussi du
    modèle et de la clé de la version 1.

## 2. Découvrir le dossier

La découverte dit de quoi parle le dossier en lisant le moins possible : un petit échantillon (par défaut 10 %
des documents, 30 au plus par tour). L'assistant dit ce qu'il pense du dossier, et vous demande de confirmer
ou de corriger. Vos réponses deviennent la **fiche d'identité** de la base, dans un bloc marqué du `README.md`
à la racine du dossier. Un `README.md` déjà présent, sans les marques de telcontar, n'est jamais touché.

=== "Votre assistant d'IA"

    Demandez : « découvre ce dossier avec telcontar ». Dans Claude Code, vous pouvez aussi lancer le prompt
    `/mcp__telcontar__discover`.

=== "L'application"

    Ouvrez la base, puis **Conversations**. Choisissez **Découvrir la base**, puis **Envoyer**. Cela utilise le
    modèle donné dans l'assistant de configuration ou dans les Réglages.

    ![L'écran Conversations de l'application, ici en anglais](../assets/screenshots/dialogue.png)

=== "La ligne de commande"

    ```bash
    cd "C:\Users\moi\Documents\Projet"
    tct init        # si l'assistant n'a pas fait de ce dossier une base
    tct scan        # l'inventaire : fichiers, dates, propriétés ; sans modèle
    tct status
    ```

    Une découverte demande un modèle : faites-la depuis votre assistant ou l'application. Sous Windows, vous
    pouvez aussi faire un clic droit sur le dossier : **Telcontar → Découvrir ce dossier** (avec le
    menu ajouté à la configuration, ou après `tct install explorer`).

## 3. Voir où en est la base

=== "Votre assistant d'IA"

    Demandez : « où en est cette base ? », ou « vérifie cette base » pour les doublons, les anciennes versions,
    les contradictions ouvertes, le rangement, les chemins et les noms trop longs.

=== "L'application"

    Le **Tableau de bord** dit ce qui attend votre décision, les prochaines étapes utiles, et la confiance à
    accorder aux documents.

    ![L'écran Tableau de bord de l'application, ici en anglais](../assets/screenshots/dashboard.png)

=== "La ligne de commande"

    ```bash
    tct status
    tct check       # doublons, anciennes versions, contradictions, rangement, noms
    ```

    ```text
    Base « Project »  profile generic, 165 documents tracked
    ╭─────────────┬────────────────────────────────────────────────────────────────────────╮
    │ Files       │ new 8       unchanged 130   modified 5   moved 10   missing 5          │
    │             │ ignored 7   duplicate 18                                               │
    ├─────────────┼────────────────────────────────────────────────────────────────────────┤
    │ Knowledge   │ L0 0       L1 153       L2 0            L3 0        L4 0   stale 0     │
    │             │ failed 0   excluded 0   quarantined 0   trashed 0                      │
    ├─────────────┼────────────────────────────────────────────────────────────────────────┤
    │ Reliability │ all 29 %      title 54 %   type 0 %   summary 0 %   date 59 %          │
    │             │ author 56 %                                                            │
    ╰─────────────┴────────────────────────────────────────────────────────────────────────╯
    Suggestion: analyse the 8 new documents
    Suggestion: review the 18 duplicates → tct duplicates
    ```

    Dans le dossier, les commandes trouvent la base seules. D'ailleurs, ajoutez `--kb <dossier>`. La ligne de
    commande répond en anglais.

- **Files** : ce que le dernier scan a vu, comme `git status`.
- **Knowledge** : ce que telcontar sait de chaque document, de `L0` (inventorié) à `L4` (validé par vous). Voir
  [Comment ça marche](../user-guide/how-it-works.md#knowledge-levels).
- **Reliability** : à quel point les champs connus sont sûrs.

## 4. Votre premier plan

Tout changement de vos fichiers est un **plan**. Vous le voyez avant qu'il s'exécute. Commencez par les copies
en double : demandez à votre assistant de « vérifier cette base », ou choisissez **Voir l'état de la base** dans
les conversations de l'application. Il liste les copies identiques et propose un plan qui met les copies en trop à la
corbeille. Une copie de chaque fichier reste.

=== "Votre assistant d'IA"

    Il montre un formulaire d'accord, ou le plan sous forme de page. Rien ne s'exécute avant votre oui.

=== "L'application"

    Ouvrez **Plans**, puis le plan : ce qui va où, puis **Approuver et appliquer** ou **Rejeter**.

    ![Un plan dans l'application, ici en anglais](../assets/screenshots/plan.png)

=== "La ligne de commande"

    ```bash
    tct plan preview <plan_id>    # les changements, les contrôles, s'il faut votre accord
    tct plan approve <plan_id>    # demande votre accord (non par défaut)
    tct plan apply <plan_id>
    ```

Les copies vont à la corbeille, `.tct/bin/<plan_id>/` dans la base. Rien n'est supprimé. Pour reprendre le
plan : **Annuler** dans le **Journal** de l'application, ou lancez `tct undo`.

## Ensuite

- Les parcours : [découverte, conversations, plan de classement, rangement, regroupement, capitalisation, bilan de
  santé](../user-guide/journeys.md).
- Quand un plan s'exécute sans vous demander : [Accord et règles](../user-guide/approval-policy.md).
- Où sont les réglages : [Configuration](configuration.md).
