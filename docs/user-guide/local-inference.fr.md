# Modèles locaux

Telcontar peut faire les petites tâches répétées sur votre processeur, avec de petits modèles : trouver par exemple les
personnes, les organisations et les données personnelles de chaque document. Rien ne quitte la machine.

C'est facultatif. Sans eux, ces tâches passent par le modèle de votre assistant, ce qui coûte plus.

## Installer

- **Paquets Windows** (MSI, zip) : le code est inclus.
- **uv :** installez le complément `local` : `uv tool install "telcontar[local]"`. Il ajoute ONNX Runtime et un découpeur
  de texte, pas PyTorch.

Les poids des modèles ne sont dans aucun paquet. Téléchargez-les avec l'assistant de configuration, ou :

```bash
tct models list               # chaque modèle : tâches, licence, éditeur, taille, installé ou non
tct models pull --dry-run     # ce qui serait téléchargé, et combien
tct models pull               # télécharge (tous, ou ceux que vous nommez)
tct models verify             # contrôle à nouveau les fichiers installés
```

`tct models pull` vérifie d'abord la place sur le disque, puis chaque fichier avec le SHA-256 fixé dans telcontar. Il
prévient quand la machine a moins de deux fois la mémoire qu'un modèle demande.

## Les modèles

| Modèle | Tâches | Taille |
|---|---|---|
| `gliner25-multi-int4` | `entities` (personnes, organisations, dates) et `pii` (e-mail, téléphone, IBAN, personne) | environ 260 Mo |
| `gliner25-decide-q8` | `classify` (type de document, étape 3 du rangement) et `prequalify` | environ 365 Mo |
| `ppocrv5-latin` | `ocr` (le texte des pages numérisées) | environ 13 Mo |

Tous sont sous licence Apache-2.0. Les deux modèles GLiNER2.5 sont de Fastino (États-Unis) sur une base de Microsoft
(États-Unis). `ppocrv5-latin` est PP-OCRv5 de PaddlePaddle, sur une base de Baidu (Chine) : origine chinoise. Ils
tournent sur le processeur seulement, avec deux fils, aussi sous Windows ARM64. Il n'y a ni modèle d'*embedding*
ni modèle local plus grand.

**Vitesse et qualité** (mesurées sur des documents de synthèse : prenez-les comme un ordre de grandeur) : le modèle
d'entités lit environ 0,25 à 0,5 document de 1 000 jetons par seconde sur un portable, avec un micro-F1 de 0,88 à 0,94. Les
deux modèles ensemble restent sous 2 Go de mémoire. Le modèle local reconnaît moins bien le type des documents : cette tâche
est désactivée par défaut.

## Les pages numérisées {#scanned-pages}

Le modèle `ppocrv5-latin` lit les images (PNG, JPEG, TIFF) et les pages de PDF sans couche de texte. Pas les images
placées dans les fichiers Office. Un document numérisé est lu à l'analyse suivante, ou quand son texte est ouvert,
jamais en arrière-plan. La recherche et l'analyse le voient ensuite comme tout document. Une page prend quelques
secondes.

Le texte d'une page numérisée peut contenir des erreurs : vérifiez un nom ou un chiffre sur la page. Une page
couchée, des colonnes côte à côte et l'écriture manuscrite sont mal lues. Sans le modèle, ou avec `ocr` réglé sur
`runtime`, ces pages ne sont pas lues : aucune image ne part vers un service pour son texte.

## Où tourne chaque tâche

Chaque tâche est `local` ou `runtime`. Vous le réglez une fois, dans `config.toml` ou dans les Réglages de l'application,
jamais par document.

| Tâche | Par défaut | Modèle local |
|---|---|---|
| `entities` | `local` | `gliner25-multi-int4` ; il trouve aussi les noms que le masquage demande |
| `pii` | `local` | `gliner25-multi-int4` |
| `ocr` | `local` | `ppocrv5-latin` |
| `pair_presort` | `local` | aucun (pas encore utilisée) |
| `classify` | `runtime` | `gliner25-decide-q8` : le type à l'analyse, et l'étape 3 du rangement (à activer) |
| `prequalify` | `runtime` | `gliner25-decide-q8` |
| `summarise` | `runtime` | aucun : toujours l'assistant |
| `extract_ku` | `runtime` | aucun : toujours l'assistant |

```toml
[routing]
classify = "local"     # activer le classeur local
```

Une tâche `local` dont le modèle ou le complément manque passe par l'assistant, et le rapport le dit. `ocr` fait
exception : les pages numérisées ne sont alors pas lues, et rien ne le dit. Chaque champ note le
modèle qui l'a produit : un changement ne refait que le travail de l'ancien.

## Téléchargements et miroirs

Les poids viennent de Hugging Face, à une révision fixée. Une entreprise peut utiliser un miroir interne organisé comme
Hugging Face (un dossier `file://` marche aussi) :

```toml
[models]
mirror = "https://mirror.example.com/hf"
```

Si une entreprise bloque Hugging Face, le miroir est la solution : aucun paquet, pas même `telcontar[local]`, ne contient
les poids.

Un administrateur peut imposer le miroir, ou couper les modèles locaux pour tous
([Déploiement en entreprise](enterprise.md)).
