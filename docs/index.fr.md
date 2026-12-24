# Telcontar

Telcontar aide un assistant d'IA à comprendre, interroger et ranger un dossier de documents sur votre
propre ordinateur. C'est un **serveur MCP** : l'assistant que vous utilisez déjà l'appelle pour scanner le
dossier, analyser les documents, répondre avec des sources et proposer un meilleur rangement. Telcontar
garde ce qu'il apprend dans un dossier `.tct/`, à côté de vos documents.

!!! note "La version 2.0 est une bêta"
    Elle est complète, et un petit groupe l'essaie sur de vrais dossiers. Gardez une copie des documents
    importants, et [dites-nous](https://github.com/reboulip/telcontar/issues/new/choose) ce qui ne va pas. La
    documentation de telcontar 1.x reste avec son code, sur la branche
    [maint/1.x](https://github.com/reboulip/telcontar/tree/maint/1.x).

---

## Les idées principales

| Idée | Ce que c'est |
|---|---|
| **Base** | Un dossier que telcontar gère. Sa mémoire est le dossier `.tct/` qu'il contient, et elle voyage avec lui. |
| **Niveau de connaissance** | Ce que telcontar sait d'un document, de `L0` (inventorié) à `L4` (validé par vous). |
| **Plan** | Une liste d'opérations sur les fichiers (déplacer, renommer, mettre à la corbeille…). Tout changement passe par un plan. Vous le voyez avant, et vous pouvez l'annuler après. |
| **Corbeille** | `.tct/bin/`, dans la base. Un fichier retiré va là. Vous seul pouvez la vider, avec `tct purge` : c'est la seule suppression de telcontar. |
| **Règles** (*policy*) | Ce que vous acceptez pour un plan de classement. Un plan qui les suit s'exécute sans vous redemander. |
| **Profil** | Un fichier Markdown qui adapte telcontar à un type de documents : types, champs, rôles. |

## Trois façons de l'utiliser

- **Serveur MCP** (`tct mcp`) : pour les assistants d'IA. `tct install <assistant>` en connecte un.
- **Ligne de commande** (`tct`) : état, scans, plans, annulation, configuration.
- **Application locale** (`tct app`) : une page dans votre navigateur, sur `127.0.0.1` seulement.

Les trois parlent à un même service local, qui démarre au besoin et s'arrête quand il ne sert plus.

---

## Par où commencer

<div class="grid cards" markdown>

- **[Premiers pas](getting-started/installation.md)**

    Installer telcontar, lancer l'assistant de configuration, créer votre première base.

- **[Guide d'utilisation](user-guide/how-it-works.md)**

    Comment marche une base, ce que vous pouvez en faire, comment connecter un assistant, quand un plan
    vous attend.

- **[Référence des outils MCP](reference/mcp-tools.md)** (en anglais)

    Chaque outil, ressource, prompt et compétence du serveur MCP.

- **[Guide du développeur](developer/contributing.md)** (en anglais)

    Préparer un clone, lancer les vérifications, construire les vues et les paquets Windows.

</div>

---

## Les principes

- **Ne jamais supprimer.** Un fichier retiré va à la corbeille.
- **Ne jamais écraser.** Un nom déjà pris reçoit un numéro, ou l'opération est ignorée.
- **Vous décidez.** Aucun outil d'IA n'approuve un plan seul, n'annule, ne restaure ni ne purge.
- **Local d'abord.** L'index, le graphe et les caches restent sur votre machine. Un assistant ne reçoit le
  texte des documents que par `doc_text`, qui applique vos réglages et note chaque lecture.
