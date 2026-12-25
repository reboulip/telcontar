# Assistants

Un **assistant d'IA** (*runtime*) est le programme où vous parlez à un modèle : Claude Code, Claude Desktop, VS Code
avec Copilot, opencode et d'autres. Telcontar s'y branche comme serveur MCP (`tct mcp`), avec des **compétences** qui
apprennent chaque parcours au modèle. L'assistant apporte le modèle ; telcontar apporte la mémoire, les outils et les
garde-fous.

## Assistants pris en charge

| Assistant | Id | Prise en charge |
|---|---|---|
| Claude Code | `claude-code` | officielle |
| Claude Desktop (et Cowork) | `claude-desktop` | officielle |
| VS Code avec Copilot | `vscode` | officielle |
| opencode | `opencode` | officielle |
| Hermes Agent | `hermes` | communauté |
| Mistral Vibe | `vibe` | communauté |

Mistral Vibe Work ne peut pas atteindre un serveur MCP local : il n'accepte que des serveurs distants.

Sans assistant, utilisez l'**assistant intégré** de l'application
([Comment ça marche](how-it-works.md#the-built-in-runtime)).

## Connecter un assistant

`tct setup` propose chaque assistant trouvé. Vous pouvez aussi le faire vous-même :

```bash
tct install --list                 # chaque assistant : trouvé ici ? connecté ?
tct install claude-code --dry-run  # montre les changements, n'écrit rien
tct install claude-code opencode   # en connecte un ou plusieurs
```

`tct install` agit pour votre compte seulement, sans droits d'administrateur. Il écrit :

- l'entrée du serveur `telcontar` (commande `tct`, argument `mcp`) dans le fichier de configuration de l'assistant ;
- les compétences, pour ceux qui ont un dossier prévu : Claude Code (`~/.claude/skills`), opencode
  (`~/.config/opencode/skills`) et Hermes (`~/.hermes/skills`).

| Assistant | Fichier de configuration |
|---|---|
| Claude Code | `~/.claude.json` |
| Claude Desktop | `claude_desktop_config.json` dans le dossier `Claude` de vos données d'application (`%APPDATA%` sous Windows, `~/Library/Application Support` sous macOS ; certaines installations Windows utilisent [un autre dossier](#claude-desktop-config-windows)) |
| VS Code | `Code/User/mcp.json` dans vos données d'application |
| opencode | `~/.config/opencode/opencode.json` |
| Hermes Agent | `~/.hermes/config.yaml` |
| Mistral Vibe | `~/.vibe/config.toml` |

Avant de changer un fichier, `tct install` en fait une copie datée dans le dossier de données (`install/backups/`). Il
garde toutes les autres clés du fichier. Un deuxième lancement ne change rien.

L'entrée contient le **chemin complet** du `tct` qui a fait l'installation, car un assistant lancé hors d'un terminal
peut ne pas trouver `tct`. `--command <programme>` en écrit un autre.

**Interdire la suppression.** Un assistant qui a un terminal peut encore supprimer des fichiers : telcontar ne garde
que ce qui passe par lui. Pour Claude Code et opencode, `tct install` affiche des règles qui interdisent les commandes de
suppression (`rm`, `rmdir`, `del`, `Remove-Item`…) et l'endroit où les coller. Il ne les écrit jamais à votre place.

### Limites connues

- Fermez Claude Code avant l'installation : quand il tourne, il réécrit `~/.claude.json`.
- Telcontar ne touche pas à un fichier JSON avec des commentaires : `tct install` affiche l'entrée à coller. De même pour
  un fichier Hermes qui a déjà une clé `mcp_servers:`.
- Telcontar ne modifie pas une compétence qui existe et diffère de la sienne : il la signale.
- Les formats viennent de la documentation de chaque éditeur. Celui d'opencode est confirmé sous Windows ; une première
  installation réelle confirme les autres.

### Claude Desktop sous Windows : où est la configuration {#claude-desktop-config-windows}

Certaines installations Windows de Claude Desktop, dont la version du Microsoft Store, ne lisent pas
`%APPDATA%\Claude`. `tct install` trouve le dossier seul : il prend le premier qui existe.

1. `%LOCALAPPDATA%\Claude-Data\claude_<id>\`
2. `%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\Claude\`
3. sinon `%APPDATA%\Claude\`

### Autoriser les outils de telcontar une fois {#approve-tools}

Claude Desktop demande avant d'utiliser un outil pour la première fois. Dans les réglages de
l'extension ou du connecteur, vous pouvez toujours autoriser chaque outil. Nous le conseillons pour
les outils qui ne font que lire (telcontar les marque en lecture seule). Pour les autres, c'est votre
choix : ce réglage ne change pas l'[accord sur les plans](approval-policy.md) de telcontar, et un
plan qui demande votre accord l'attend toujours. Dans Claude Code, une règle de permission de ses
réglages nomme un outil `mcp__telcontar__<tool>`.

## Déconnecter un assistant

```bash
tct uninstall claude-code
```

Cela retire exactement ce que `tct install` a écrit. Si le fichier n'a pas changé depuis, la copie revient à l'octet
près. Si vous l'avez modifié, seule l'entrée `telcontar` part. Une compétence ne part que si elle est encore celle de
telcontar. `tct uninstall --all` déconnecte tous les assistants
([Désinstaller](../getting-started/installation.md#uninstall)).

## Autres façons de connecter

- **Extension Claude Desktop.** La version Windows a une extension `.mcpb` qui porte sa propre copie de telcontar. Le
  format est ouvert, mais nous la testons dans Claude Desktop seulement
  ([Installation](../getting-started/installation.md#claude-desktop-extension-mcpb)). Prenez-la, ou
  `tct install claude-desktop`, pas les deux.
- **Plugin Claude Code.** Le dépôt est aussi une place de marché de plugins : le plugin `telcontar` contient l'entrée du
  serveur et les compétences. Il demande `tct` dans votre PATH. Il n'est pas encore vérifié dans un vrai Claude Code.

## Quelle base le serveur utilise

Un appel peut nommer une base (`kb` : un id ou un chemin absolu). Sinon, le serveur prend, dans l'ordre : l'option
`--kb` de `tct mcp`, la base qui contient le dossier courant de l'assistant, ou la seule base ouverte. Le serveur parle
la langue de la base, sinon la vôtre.

## Menu du clic droit de Windows

```bash
tct install explorer
```

Cela ajoute un sous-menu **Telcontar** au clic droit sur un dossier, ou sur le fond d'un dossier. Sous Windows 11, il est
dans **Afficher d'autres options**. La commande écrit des clés dans le registre de votre compte
(`HKCU\Software\Classes\Directory\shell` et `Directory\Background\shell`), sans droits d'administrateur.

| Entrée | Effet |
|---|---|
| **Ouvrir le tableau de bord** | ouvre l'application sur le tableau de bord de la base qui contient le dossier (sinon, sur la liste des bases) |
| **Découvrir ce dossier** | fait du dossier une base si aucune ne le contient, le scanne, et ouvre les conversations sur la découverte |
| **Classer les nouveaux fichiers** | scanne la base et range les documents du dossier avec les étapes locales seulement ; il faut une base avec un plan de classement (sans lui, l'application s'ouvre sur ce parcours) |
| **Ouvrir dans mon agent** | lance, dans le dossier, le premier assistant connecté trouvé dans votre PATH (Claude Code, opencode, VS Code, Hermes, Vibe) |

Aucune entrée n'appelle un modèle d'elle-même. Une console montre le résultat et attend Entrée après **Découvrir** et
**Classer**.

Les libellés suivent votre langue au moment de l'installation (celle de Windows si vous n'en avez pas choisi) ; relancez
`tct install explorer` après un changement. `tct uninstall explorer` retire le sous-menu, sauf si vous avez modifié ses
clés.

!!! tip
    Sous Windows 11, **Maj** + clic droit ouvre directement le menu complet.
