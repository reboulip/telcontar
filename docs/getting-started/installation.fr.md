# Installation

Telcontar tourne sous Windows, Linux et macOS. Sous Windows, des paquets s'installent sans Python. Partout,
vous pouvez l'installer avec [uv](https://docs.astral.sh/uv/).

| Vous voulez | Prenez |
|---|---|
| Windows, sans Python, avec `tct` dans le PATH | le [MSI](#windows-msi) |
| Windows, sans programme d'installation | le [zip](#windows-zip) |
| Claude Desktop seulement, sous Windows | l'[extension MCPB](#claude-desktop-extension-mcpb) |
| Tout système, ou le code le plus récent | [uv](#with-uv-any-os) |

Après l'installation, un assistant de configuration vous demande ce que vous voulez. C'est le même à trois
endroits : ouvrez **Telcontar** dans le menu Démarrer de Windows, lancez `tct app`, ou lancez `tct setup`
pour répondre dans un terminal. L'application le montre à la première ouverture. Voir le
[démarrage rapide](quickstart.md).

!!! warning "Sur un ordinateur professionnel"
    Faites valider l'installation par votre service informatique avant de commencer, quel que soit le
    paquet. Les fichiers ne sont pas signés, et telcontar donne le texte de vos documents à un modèle d'IA.
    Cette page dit comment chaque paquet se comporte, pas que votre organisation l'autorise : une
    installation sans son accord est à vos risques. Pour votre service informatique :
    [Déploiement en entreprise](../user-guide/enterprise.md).

---

## Paquets Windows

Chaque version a ses fichiers Windows pour **x64** et **ARM64**. Prenez celui de votre PC (Paramètres →
Système → Informations système → Type du système). Ils sont sur la
[page des versions](https://github.com/reboulip/telcontar/releases), seulement quand toute la construction
Windows a réussi.

| Fichier | Ce que c'est |
|---|---|
| `telcontar-<version>-windows-<arch>.msi` | Installation pour votre compte seulement. Sans droits d'administrateur. |
| `telcontar-<version>-windows-<arch>.zip` | Le même programme, sans installation. |
| `telcontar-<version>-windows-<arch>.mcpb` | Extension pour Claude Desktop. |

Chaque fichier a un `.sha256` à côté de lui. Voir [Vérifier un téléchargement](#verify-a-download).

Les paquets contiennent le programme `tct.exe` et tout ce qu'il lui faut, y compris le code des modèles
locaux (les poids des modèles se téléchargent plus tard, à votre demande).

### Les fichiers ne sont pas signés

Windows SmartScreen peut afficher « Windows a protégé votre ordinateur » :

1. Choisissez **Informations complémentaires**.
2. Choisissez **Exécuter quand même**.

Sur un PC géré, une règle de contrôle des applications peut bloquer les programmes non signés. C'est le
choix de votre organisation : demandez à votre service informatique.

Le premier démarrage est lent : Microsoft Defender analyse le programme. Les suivants sont rapides.

### Windows bloque une base dans Documents {#protected-folders}

Windows peut protéger Documents, Bureau et Images contre les ransomwares, même quand OneDrive les contient
(« Dispositif d'accès contrôlé aux dossiers »). Un programme que Windows ne connaît pas ne peut pas y écrire :
telcontar ne peut donc pas y créer une base. L'erreur est `write_refused` (en 2.0.0, `internal`). L'app
affiche alors **Autoriser telcontar** : cliquez, puis dites oui à Windows. Dans un terminal, lancez
`tct allow-folders`. À la main :

1. Ouvrez **Sécurité Windows → Protection contre les virus et menaces → Protection contre les ransomwares**.
2. Choisissez d'autoriser une application via l'accès contrôlé aux dossiers, et ajoutez
   `%LOCALAPPDATA%\Programs\Telcontar\tct.exe` (avec le zip, le `tct.exe` que vous lancez). Windows demande
   les droits d'administrateur.
3. Lancez `tct daemon --stop`, puis rouvrez telcontar : Windows lit l'autorisation au démarrage du programme.

Ou gardez la base dans un dossier non protégé. Sur un PC géré, demandez à votre service informatique.

### MSI Windows {#windows-msi}

Ouvrez le fichier `.msi`. Il installe pour votre compte seulement :

- le programme va dans `%LOCALAPPDATA%\Programs\Telcontar` ;
- ce dossier s'ajoute à votre `PATH`, donc `tct` marche dans un **nouveau** terminal ;
- une entrée **Telcontar** du menu Démarrer ouvre l'application locale (`tct app`).

Si vous voyez « Cette installation est interdite par la stratégie système » (**erreur 1625**), votre PC
réserve les paquets MSI aux administrateurs. C'est courant sur les PC gérés : demandez à votre service
informatique de déployer le MSI, ou de valider le zip. Sur un PC personnel, prenez le zip.

Pour mettre à jour, voir [Mettre à jour](#update).

### Zip Windows {#windows-zip}

Le zip n'a pas de programme d'installation. En entreprise, faites-le valider par votre service informatique,
comme tout autre programme.

Décompressez-le où vous voulez. Il contient un dossier `telcontar-<version>-windows-<arch>` avec `tct.exe`.
Lancez `tct.exe` depuis ce dossier, ou ajoutez vous-même le dossier à votre `PATH`.

### Extension Claude Desktop (MCPB) {#claude-desktop-extension-mcpb}

Un fichier `.mcpb` est un serveur MCP local avec sa description. Le
[format est ouvert](https://github.com/modelcontextprotocol/mcpb) : d'autres programmes peuvent le lire. Nous
testons le nôtre dans Claude Desktop seulement. Pour les autres assistants, utilisez `tct install`
([Assistants](../user-guide/runtimes.md)).

Prenez le `.mcpb` de votre architecture, puis, au choix :

- double-cliquez sur le fichier (le plus simple) ;
- ou faites-le glisser dans la fenêtre de Claude Desktop ;
- ou passez par les menus de Claude Desktop, donnés ici sous leur nom anglais : **Settings →
  Extensions → Advanced settings → Install Extension**. Dans les versions récentes : **Settings →
  Desktop app**, puis **Manage** à côté de **Extensions**.

Voyez ensuite [Autoriser les outils de telcontar une fois](../user-guide/runtimes.md#approve-tools).
L'extension lance `tct.exe mcp` depuis sa propre copie de telcontar. Elle n'ajoute pas `tct` à votre PATH : pour la ligne de commande et l'application, installez aussi
le MSI ou le zip.

Prenez l'extension **ou** `tct install claude-desktop`, pas les deux : sinon Claude Desktop a deux serveurs
telcontar.

---

## Avec uv (tout système) {#with-uv-any-os}

[Installez uv](https://docs.astral.sh/uv/getting-started/installation/) d'abord. uv trouve ou télécharge un
Python pour vous. Telcontar marche avec Python 3.14 et 3.15. Le complément `local` ci-dessous s'arrête à 3.14,
car ONNX Runtime n'a pas encore de paquet pour 3.15.

```bash
uv tool install telcontar
```

Pour lancer aussi de petits modèles sur votre processeur ([modèles locaux](../user-guide/local-inference.md)) :

```bash
uv tool install "telcontar[local]"
```

Vous pouvez aussi installer le wheel joint à une version :

```bash
uv tool install ./telcontar-<version>-py3-none-any.whl
```

Sous Windows ARM64, uv compile une dépendance (`relate-db`) : il faut les outils Rust. Le MSI et le zip ARM64
n'en ont pas besoin.

Vérifiez l'installation :

```bash
tct --version
tct install --list     # les assistants trouvés sur cette machine
```

Pour travailler sur telcontar lui-même, voir [Contribuer](../developer/contributing.md) (en anglais).

## Menu du clic droit sous Windows {#explorer-menu}

Un menu **Telcontar** sur les dossiers de l'Explorateur Windows : ouvrir le tableau de bord, découvrir le
dossier, classer les nouveaux fichiers, l'ouvrir dans votre agent. Sous Windows 11, il est dans **Afficher
plus d'options**. La configuration le propose (l'application et `tct setup`), dans votre langue. Vous pouvez
aussi l'ajouter ou le retirer vous-même :

```bash
tct install explorer
tct uninstall explorer
```

---

## Vérifier un téléchargement {#verify-a-download}

Chaque fichier a deux preuves :

- un **fichier `.sha256`**, `<empreinte>  <nom du fichier>` ;
- une **attestation de provenance** : elle prouve que la chaîne de publication de ce dépôt a construit le
  fichier.

Vérifiez l'empreinte dans PowerShell (la réponse doit être `True`) :

```powershell
$f = "telcontar-<version>-windows-x64.msi"
(Get-FileHash $f -Algorithm SHA256).Hash -eq (Get-Content "$f.sha256").Split(" ")[0]
```

Sous Linux (`shasum -a 256 -c` sous macOS) :

```bash
sha256sum -c telcontar-<version>-py3-none-any.whl.sha256
```

Vérifiez l'attestation avec la [ligne de commande de GitHub](https://cli.github.com/) :

```bash
gh attestation verify <file> --repo reboulip/telcontar
```

### Liste des composants (SBOM)

Chaque version porte aussi des fichiers SBOM CycloneDX, chacun avec son `.sha256` et son attestation :

| Fichier | Contenu |
|---|---|
| `telcontar-<version>-source.cdx.json` | les dépendances verrouillées du wheel et du sdist, avec chaque complément |
| `telcontar-<version>-windows-<arch>.cdx.json` | l'environnement de construction de ce paquet Windows (outils de construction compris) |

---

## Mettre à jour {#update}

**Depuis l'application :** Réglages → **Version** → **Chercher une nouvelle version**. Avec le MSI, un clic de
plus télécharge la nouvelle version, vérifie son SHA-256 et l'installe : telcontar s'arrête, puis s'ouvre à
nouveau dans un autre onglet. `tct update` fait la même chose dans un terminal.

L'application cherche une nouvelle version à chaque ouverture, et montre un bouton en haut quand il y en a
une. Elle n'installe rien sans votre clic. Elle demande à GitHub la liste des versions, et n'envoie rien sur
vous. Pour arrêter cela, décochez la case au même endroit.

| Installé avec | Pour mettre à jour |
|---|---|
| le MSI | l'application ou `tct update`, ou ouvrez vous-même le nouveau MSI |
| uv | `tct daemon --stop`, puis `uv tool upgrade telcontar` |
| le zip | décompressez le nouveau, et retirez l'ancien dossier |
| l'extension MCPB | installez le nouveau `.mcpb` dans Claude Desktop |

Vos réglages, vos bases et vos assistants connectés restent. Les compétences de vos assistants suivent la
nouvelle version, sauf si vous les avez modifiées. Une mise à jour par MSI arrête les serveurs telcontar que
vos applications d'IA gardent ouverts : fermez ces applications et rouvrez-les.

Un MSI plus ancien ne s'installe pas sur une version plus récente. Pour revenir en arrière, désinstallez
d'abord ; vos données restent.

---

## Désinstaller {#uninstall}

Telcontar écrit des choses hors de son dossier : des entrées dans les fichiers de configuration de vos
assistants, des compétences, le menu du clic droit de Windows, des clés dans le trousseau du système.
Retirez-les d'abord, puis le programme.

```bash
tct uninstall --all
```

1. Il arrête le service local.
2. Il reprend ce que telcontar a installé : les entrées et les compétences des assistants, ce que `tct setup` a
   noté, le menu du clic droit et les clés des services de telcontar. Un fichier que vous avez modifié depuis
   garde vos changements ; seule l'entrée telcontar part.
3. Il demande s'il faut retirer le dossier de données (réglages, index des bases, modèles téléchargés). La
   réponse par défaut est non. `--keep-data` ou `--remove-data` répond à l'avance.

Le dossier de données reste aussi sans terminal, avec `--json`, ou quand une étape échoue (relancez la
commande). Si vous le gardez, les services restent dans `config.toml` sans leur clé : redonnez-la dans les
Réglages après une nouvelle installation.

Puis retirez le programme :

- **MSI :** Paramètres → Applications → Telcontar → Désinstaller. Le MSI lance aussi
  `tct uninstall --all --keep-data`, et il garde votre dossier de données (`%LOCALAPPDATA%\telcontar`).
- **Zip :** supprimez son dossier.
- **MCPB :** retirez l'extension dans les paramètres de Claude Desktop.
- **uv :** `uv tool uninstall telcontar`.

**Jamais retirés**, quelle que soit la désinstallation :

- vos documents ;
- le dossier `.tct/` de chaque base, avec sa corbeille (`.tct/bin/`) et sa mémoire. `tct uninstall --all`
  affiche le chemin de chacun : supprimez-le à la main si vous le voulez ;
- la fiche d'identité `README.md` qu'une base a écrite à sa racine ;
- les règles machine posées par un administrateur ([Déploiement en entreprise](../user-guide/enterprise.md)) ;
- le dossier et la clé de telcontar 1.x.

Pour retirer un seul assistant : `tct uninstall <assistant>` (par exemple `tct uninstall opencode`). Voir
[Assistants](../user-guide/runtimes.md).
