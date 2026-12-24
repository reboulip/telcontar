# Déploiement en entreprise

Cette page est pour les administrateurs. Elle couvre les **règles machine** (qu'un utilisateur ne peut pas assouplir), une
configuration silencieuse, et les contrôles possibles sur un téléchargement.

Les règles machine ne sont pas les [règles](approval-policy.md#the-policy) d'une base : celles-là appartiennent à
l'utilisateur, par plan de classement.

## Les règles machine

Elles imposent des réglages à chaque utilisateur d'un ordinateur. Telcontar les applique partout où il lit le `config.toml`
de l'utilisateur : le mode d'accord, l'envoi de texte et le choix des modèles voient tous les valeurs effectives. Un service
local en marche suit un changement sans redémarrer.

Priorité : **règles machine > réglages de l'utilisateur > réglages de la base**. Un utilisateur ou une base peut toujours
être plus strict.

### Où elles sont

| Système | Fichier |
|---|---|
| Windows | `<ProgramData>\telcontar\policy.toml` (en général `C:\ProgramData\telcontar\policy.toml`) |
| Linux | `/etc/telcontar/policy.toml` |
| macOS | `/Library/Application Support/telcontar/policy.toml` |

Sous Windows, telcontar lit aussi la clé de registre `HKLM\Software\Policies\telcontar`, pour un déploiement par stratégie de
groupe ou Intune. Pour chaque réglage, le registre l'emporte sur le fichier.

Aucune variable d'environnement ne déplace ces sources, pas même `TCT_HOME`.

### Qui peut les écrire

- **Windows :** le fichier compte seulement quand son propriétaire, et celui de son dossier, est SYSTEM ou
  BUILTIN\Administrators. Un fichier créé depuis une invite normale appartient à l'utilisateur et est ignoré : créez le
  dossier et le fichier depuis une invite élevée. La clé sous HKLM est acceptée telle quelle.
- **Linux et macOS :** le fichier compte seulement quand root le possède, avec son dossier, et que ni le groupe ni les autres
  ne peuvent les écrire.

Un fichier ignoré est noté au journal et n'arrête jamais telcontar. Un utilisateur ne peut donc ni imposer des règles, ni
casser les vôtres.

### Format

Le fichier prend les clés de `config.toml`, plus `schema = 1` et une table `[allow]` :

```toml
schema = 1

[approval]
mode = "destructive_only"

[egress]
mode = "local_only"
local_runtimes = ["mcp:corp-agent"]

[sensitivity]
default = "mask"
labels = { "Highly Confidential" = "block" }

[models]
mirror = "https://artifacts.example.com/hf"

[allow]
provider_hosts = ["api.mistral.ai"]
models = ["mistral-5-nano"]
profiles = ["generic", "is_it_project"]
local_inference = true
updates = false               # votre organisation déploie les nouvelles versions
```

Dans le registre, le nom de chaque valeur est la clé avec des points, sans tenir compte des majuscules : `approval.mode`,
`egress.mode`, `allow.provider_hosts`, `sensitivity.labels.<étiquette>`. Types :

| Type du registre | Lu comme |
|---|---|
| `REG_SZ`, `REG_EXPAND_SZ` (non développé) | un texte |
| `REG_DWORD` 0 ou 1 | un booléen |
| `REG_MULTI_SZ` | une liste |

Tout autre type est refusé (voir plus bas). La clé n'a pas de sous-clé.

### Ce que fait un réglage

| Sorte | Réglages | Effet |
|---|---|---|
| **Plancher** | `approval.mode` (`never` < `policy` < `destructive_only` < `always`), `egress.mode` (`allowed` < `local_only`), `sensitivity.*` (`allow` < `mask` < `block`) | La valeur la plus stricte, de la machine ou de l'utilisateur, l'emporte. |
| **Valeur imposée** | `egress.local_runtimes`, `routing.<tâche>`, `models.mirror` | La valeur de la machine remplace celle de l'utilisateur. |
| **Liste permise** | `allow.provider_hosts` (un hôte, ou `*.domaine`), `allow.models` (noms exacts pour l'assistant intégré), `allow.profiles` (ids de profils fournis), `allow.local_inference` (`true` par défaut) | Tout ce qui est hors de la liste est refusé. Une base dont le profil est hors de `allow.profiles` ne s'ouvre pas. |

Notes :

- Toute clé `sensitivity` de la machine, sauf `enabled = false`, active le contrôle des données sensibles.
- Chaque classe de données et chaque étiquette a pour plancher la valeur de la machine, sinon son `default`. Les noms
  d'étiquettes se comparent sans tenir compte des majuscules.
- `allow.updates = false` : telcontar ne cherche jamais de nouvelle version, ni dans l'application ni avec `tct update`.
- `allow.local_inference = false` envoie toute tâche à l'assistant (il l'emporte sur une valeur imposée) et refuse tout
  téléchargement de modèle.

### Ce que voit l'utilisateur

- L'écran **Réglages** montre chaque valeur imposée comme **verrouillée**, et nomme les sources en vigueur.
- Un changement interdit est refusé avant toute écriture, avec l'erreur `policy_locked` (code de sortie 3 en ligne de
  commande). Le message nomme le réglage et sa source. Cela couvre :
    - les réglages ;
    - les services et modèles hors des listes : au réglage, à la configuration et à l'usage ;
    - un profil hors de la liste : à la création d'une base, ou quand le profil d'une base en étend un ;
    - le téléchargement de modèles quand les modèles locaux sont coupés.
- Un plancher se voit par les refus habituels : un plan qui attend un accord (`approval_required`), un texte refusé à un
  assistant (`egress_blocked`).

### En cas d'erreur, tout s'arrête

Une source acceptée mais inutilisable arrête chaque commande qui lit la configuration, avec `config_invalid`. Le message
nomme la source et renvoie vers l'administrateur. Les causes :

- un fichier illisible, ou qui n'est pas du TOML valide ;
- une clé inconnue, une valeur du mauvais type, ou un `schema` plus récent ;
- une valeur de registre d'un autre type.

### Limites connues

- Sous Windows, seul le propriétaire du fichier et du dossier est contrôlé, pas la liste d'accès.
- `allow.local_inference = false` avec une règle `mask` ou `block` pour `person` refuse tout document aux assistants non
  locaux (`pii_unchecked`) : aucun modèle local ne trouve les noms.
- `tct uninstall --all` ne touche jamais aux règles machine, ni à rien sous HKLM ou ProgramData.

!!! note "État de la validation"
    La source du registre et le contrôle du propriétaire sont testés sur les machines Windows de GitHub, avec les valeurs
    sous une clé de test. Vérifié à la main en décembre 2026 : un fichier écrit sans droits d'administrateur est ignoré (deux
    PC Windows 11) ; écrit avec ces droits, ou par la clé de registre, il verrouille le réglage (un PC).

## Configuration silencieuse

`tct setup --answers setup.toml` lance l'[assistant de configuration](../getting-started/quickstart.md) sans question : le
fichier vaut accord de l'utilisateur, et les changements listés sont faits.

```toml
language = "fr"
runtimes = ["claude-code", "vscode"]
explorer = true                  # le menu du clic droit des dossiers (Windows seulement)
models = ["gliner25-multi-int4"]
base = "D:\\Projets\\SIRH"
profile = "is_it_project"
check = true

[provider]
id = "corp"
base_url = "https://api.mistral.ai/v1"
model = "mistral-5-nano"
# api_version = "2024-10-21"     # Azure OpenAI seulement
key_env = "TCT_PROVIDER_KEY"     # la variable d'environnement qui contient la clé
```

- Le fichier ne contient jamais de clé : un champ `key` est refusé, comme une variable `key_env` absente. La clé va dans le
  trousseau de l'utilisateur.
- Les champs inconnus sont refusés. Tous les champs sont facultatifs.
- `explorer = true` est refusé hors de Windows (`not_supported`), avant tout changement. `tct uninstall explorer`
  retire le menu.
- **Depuis telcontar 1.x.** Sans `[provider]` dans le fichier ni dans telcontar 2, la configuration reprend l'adresse, le
  modèle et la clé de la version 1, si les règles machine les permettent. Une `base` organisée par la version 1 est migrée. La
  liste des changements dit les deux. Les réglages de la version 1 restent tels quels.
- Le même fichier lancé deux fois ne change rien la deuxième fois.
- `tct setup --answers setup.toml --dry-run` liste les changements et n'en fait aucun.
- `tct uninstall setup` reprend ce que l'assistant a noté (clés de configuration, trousseau, modèles téléchargés). Une base
  créée reste.

## Paquets

- Le MSI Windows est **par utilisateur** et ne demande pas de droits d'administrateur. La version 2.0 n'a pas de paquet par
  machine. Si la stratégie de Windows Installer réserve les MSI aux administrateurs (erreur 1625), déployez le MSI avec vos
  outils, ou validez le zip.
- L'**accès contrôlé aux dossiers** de Defender, quand votre organisation l'active, empêche telcontar d'écrire
  dans Documents, Bureau et Images, car il ne connaît pas le programme. Un utilisateur sans droits
  d'administrateur ne peut pas l'autoriser : ajoutez pour lui `%LOCALAPPDATA%\Programs\Telcontar\tct.exe` aux
  applications autorisées (Intune, stratégie de groupe, ou
  `Add-MpPreference -ControlledFolderAccessAllowedApplications`).
- Les fichiers ne sont pas signés. Une règle qui bloque les programmes non signés les bloque.
- Chaque fichier a un `.sha256`, une attestation de provenance et un SBOM
  ([Vérifier un téléchargement](../getting-started/installation.md#verify-a-download)).
- La CI contrôle les dépendances verrouillées avec `pip-audit` à chaque changement. Les alertes acceptées sont listées, avec
  une raison et une date de revue, dans `.github/pip-audit-exceptions.txt`.
