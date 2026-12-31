# Configuration

La plupart des gens n'éditent jamais de fichier : `tct setup` et l'écran **Réglages** de l'application
(`tct app`) règlent l'essentiel. Cette page dit où sont les réglages et ce que fait chacun.

Il y a trois niveaux. Pour la sécurité, le niveau le plus strict gagne toujours :

1. les **règles machine** qu'un administrateur pose ([Déploiement en entreprise](../user-guide/enterprise.md)) ;
2. vos **réglages**, `config.toml` dans le dossier de données ;
3. les **réglages de la base**, `.tct/kb.toml` dans chaque base. Ils voyagent avec le dossier : ils peuvent
   seulement rendre un réglage plus strict.

## Le dossier de données {#the-data-folder}

Telcontar garde ses propres fichiers dans un dossier de données, hors de vos documents :

| Système | Dossier par défaut |
|---|---|
| Windows | `%LOCALAPPDATA%\telcontar` |
| Linux | `~/.local/share/telcontar` |
| macOS | `~/Library/Application Support/telcontar` |

| Dedans | Quoi |
|---|---|
| `config.toml` | vos réglages |
| `kbs/<id de la base>/` | pour chaque base : l'index local, le graphe de connaissances, le cache du texte, le journal des textes envoyés, la preuve de votre accord sur des règles, et l'étalonnage. `tct rebuild --all` refait l'index et le graphe depuis la base |
| `models/` | les poids des modèles locaux (`tct models pull`) |
| `daemon/` | le verrou, le numéro de processus et les journaux du service local (telcontar n'y écrit ni nom, ni dossier, ni contenu de document) |
| `updates/` | la dernière mise à jour téléchargée, et son journal |
| `install/` | la liste de ce qui est installé, et les copies des fichiers que `tct install` a changés |

**`TCT_HOME`.** Cette variable d'environnement choisit un autre dossier de données. Chaque dossier a son propre
service local : deux valeurs donnent deux installations séparées. Elle ne déplace pas les règles machine.

## `config.toml`

- Sans fichier, les valeurs par défaut s'appliquent. Une lecture ne crée jamais le fichier.
- Le service local relit le fichier quand il change, sauf les clés `[daemon]`, lues à son démarrage.
- Un fichier qui n'est pas du TOML valide arrête chaque commande avec `config_invalid`.
- La clé du modèle n'est jamais dans ce fichier : elle est dans le trousseau du système.

```toml
language = "fr"                  # en, fr ou de : l'application, les prompts et les sorties

[approval]
mode = "policy"                  # always | destructive_only | policy | never

[egress]
mode = "allowed"                 # allowed | local_only
local_runtimes = []              # les clients MCP que vous déclarez locaux, ex. ["mcp:my-local-agent"]

[sensitivity]
enabled = false                  # désactivé par défaut
default = "allow"                # allow | mask | block
labels = {}                      # étiquette Microsoft Purview → action
pii = {}                         # email, phone, iban, person → action

[routing]                        # où tourne chaque tâche : local (ce processeur) ou runtime (un modèle)
entities = "local"
pii = "local"
ocr = "local"                    # le texte des pages numérisées ; runtime : elles ne sont pas lues
pair_presort = "local"
prequalify = "runtime"
classify = "runtime"
summarise = "runtime"
extract_ku = "runtime"

[models]
# mirror = "https://mirror.example.com/hf"   # un miroir interne pour les modèles (sinon : Hugging Face)

[updates]
check = true                     # chercher une nouvelle version à chaque ouverture de l'application

[graph]
engine = "relate"                # relate (par défaut) | ladybug (demande le complément ladybug)

[runtime]
provider = "default"             # le service qu'utilise l'assistant intégré
parallel = 4                     # documents lus à la fois par un passage sans écran, de 1 à 8 ; 1 pour un
                                 # modèle local ou une limite de débit stricte (fichier seulement)

[providers.default]
base_url = "https://api.mistral.ai/v1"
model = "mistral-5-nano"
api = "chat_completions"         # chat_completions | responses
# api_version = "2024-10-21"     # Azure OpenAI seulement
price_input_per_m = 0.105        # votre prix par million de jetons, pour les estimations :
price_output_per_m = 0.30        # vérifiez-le sur la page de votre fournisseur

[daemon]
idle_timeout = 900               # secondes sans client ni tâche avant l'arrêt du service local
watch = true                     # scanner à nouveau une base quand ses fichiers changent
watch_debounce = 2.0             # durée maximale d'une série de changements, en secondes ; une demi-seconde de calme la ferme
```

Vous changez le mode d'accord dans les Réglages de l'application ou dans ce fichier. Aucune variable
d'environnement, aucun outil et aucun modèle d'IA ne le change. Voir
[Accord et règles](../user-guide/approval-policy.md).

## Les réglages dans l'application

L'écran **Réglages** de `tct app` change :

- la langue de l'application, et la langue fixée pour une base ;
- le mode d'accord ;
- où tourne chaque tâche, l'envoi de texte à l'extérieur et la liste des assistants locaux ;
- les services de modèle : en ajouter, modifier ou retirer un, enregistrer sa clé, choisir celui qui sert, vérifier
  qu'il répond ;
- le profil de la base (un formulaire, voir [Profils](../user-guide/profiles.md)).

Un réglage imposé par les règles machine est montré comme verrouillé. L'écran relance aussi l'assistant de
configuration.

**Les erreurs.** **Réglages**, **Erreurs** (**Voir les erreurs**) montre les erreurs du journal. **Copier**, puis
**Ouvrir le formulaire** : le formulaire sur GitHub est public, lisez donc le texte avant de le coller. L'application
n'envoie rien. La page donne le chemin du journal complet, comme `tct daemon --status`.

## Services de modèle et clés

L'assistant intégré (les conversations de l'application, `tct analyze --run`, `tct ventilate --llm`) demande un service
compatible OpenAI. Vous n'en avez pas besoin avec Claude Code, VS Code ou un autre assistant : ils ont leur
propre modèle.

- Un service est une table `[providers.<id>]`. Son `base_url` doit être en `https`, ou en `http` vers cette
  machine seulement (`localhost`, `127.0.0.1`, `::1`) : une clé ne traverse jamais un réseau en clair.
- Azure OpenAI : donnez `api_version`.
- La clé est dans le trousseau du système (Gestionnaire d'identification de Windows, trousseau de macOS, Secret
  Service sous Linux) : une entrée par service, nommée `telcontar.provider.<id>`, utilisateur `api_key`.
  Donnez-la avec `tct setup` ou l'application. Sans trousseau utilisable, telcontar refuse de garder ou de lire
  une clé : il n'y a pas de repli en clair.
- Vous seul donnez le service et la clé. Aucun outil MCP ne peut les changer : un modèle ne choisit jamais où
  vont ses propres appels.
- Pour modifier ou retirer un service, ouvrez **Réglages**, **Votre modèle**, puis **Modifier** à côté de lui.
  **Retirer ce service et sa clé** supprime les deux tout de suite. S'il était celui qui sert, aucun service ne sert
  tant que vous n'en avez pas choisi un. Sans trousseau accessible, rien n'est retiré.
- Les prix sont les vôtres, pour les estimations. Sans prix, l'estimation donne les jetons seulement.

## Texte envoyé et données sensibles {#egress-and-sensitivity}

**L'envoi** (*egress*) est du contenu de document qui quitte telcontar pour un modèle. Un assistant obtient le
texte par `doc_text`, et une page en image par `doc_image`. Telcontar contrôle chaque lecture et la note (par
passage pour le texte), dans l'index local de la base. Les commandes locales (`tct`, l'application) et les modèles locaux ne sont pas un envoi.

- `[egress] mode = "local_only"` refuse le texte à tout assistant, sauf ceux de `local_runtimes`. Le nom d'un
  client est `mcp:` suivi du nom qu'il se donne (par exemple `mcp:claude-code`) ; `tct log` le montre dans la
  colonne **by**. En l'ajoutant, vous affirmez qu'il tourne ici ; telcontar ne peut pas le prouver.
- Une base peut être plus stricte dans son `.tct/kb.toml` : `[egress] mode = "local_only"`, ou
  `allowlist_dirs = ["Public", "Specs/Released"]` pour ne donner que le texte de ces dossiers.
- L'assistant intégré envoie ce qu'il lit au service que vous avez choisi. En mode local, il est refusé aussi,
  sauf si vous le déclarez local.

**Les données sensibles** ne sont pas contrôlées par défaut. Avec `enabled = true`, chaque lecture l'est :

- **Étiquettes** : l'étiquette Microsoft Purview d'un fichier Office. `block` refuse le document, `mask` masque
  toute donnée personnelle dedans.
- **Données personnelles** : adresses e-mail, numéros de téléphone et IBAN (trouvés par motif), et noms de
  personnes (trouvés par le modèle local). `mask` les remplace (`[EMAIL]`, `[PHONE]`, `[IBAN]`, `[PERSON]`) ;
  `block` refuse le document.
- Une règle `person` qui masque ou bloque exige que le modèle local ait lu le document (`tct analyze`, avec
  `entities` en `local`). Sinon la lecture est refusée (`pii_unchecked`) : dans le doute, telcontar refuse.
- Une page en image ne peut pas être masquée. Quand une règle masque ou bloque, telcontar lit d'abord la page
  avec la [reconnaissance de texte locale](../user-guide/local-inference.md#scanned-pages), et refuse l'image
  s'il y trouve ces données ou s'il ne peut pas la vérifier. Il ne vérifie que le texte : ni visages, ni
  signatures, ni écriture manuscrite.
- Les étiquettes des PDF ne sont pas encore lues.

## Où tourne chaque tâche

Chaque tâche d'analyse tourne sur le processeur de cette machine (`local`, avec les
[modèles locaux](../user-guide/local-inference.md)) ou par un modèle (`runtime`). Vous le réglez une fois, pour
toutes les bases. Une tâche `local` dont le modèle n'est pas installé passe par l'assistant, et le rapport le dit
(sauf `ocr` : les pages numérisées ne sont alors pas lues).

## Réglages d'une base : `.tct/kb.toml`

`tct init` écrit ce fichier. Vous pouvez l'éditer ; telcontar garde vos commentaires et les clés inconnues.

| Clé | Sens |
|---|---|
| `name` | Nom affiché (par défaut : le nom du dossier). |
| `profile` | L'id d'un profil fourni, ou `local` pour le `.tct/profile.md` de la base. |
| `lang` | Fixe la langue de cette base (`en`, `fr`, `de`). |
| `approval_mode` | Un mode d'accord plus strict pour cette base. Il n'assouplit jamais le vôtre. |
| `auto_scan` | `false` : pas de nouveau scan quand les fichiers changent. |
| `[budget] cap_tokens` | Le maximum de jetons d'un passage de l'assistant intégré dans cette base (0 : sans limite). |
| `[egress]` | `mode` et `allowlist_dirs`, ci-dessus. |
| `[discovery]` | `sample_ratio` (0.10 par défaut) et `sample_cap` (30 par défaut) : la taille d'un tour de découverte. |
| `[trash] remind_days` | Après combien de jours à la corbeille l'application propose de supprimer les fichiers (60 par défaut, 30 au moins ; 0 : jamais). Aussi dans les réglages de l'application. |

**`.tctignore`**, à la racine de la base, exclut des fichiers et des dossiers, avec la syntaxe de `.gitignore`.
`.tct/` et la corbeille sont toujours exclus.
