# libs/php : bibliothèques communes des services PHP

## 1. Présentation et rôle

Racine des bibliothèques PHP partagées du monorepo. Elle ne contient qu'un paquet,
[`watchstore-common`](watchstore-common/README.md) (`watchstore/common`) : vérification JWT et rôles,
logs JSON au format commun, client HTTP résilient. Règle du monorepo (ADR-010) : une bibliothèque commune
par langage (`libs/python`, `libs/php`), jamais de code partagé entre langages, et
rien de métier.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  LP["libs/php"] --> WC["watchstore-common"]
  IMG["services/catalog-service/Dockerfile<br/>COPY libs/php /libs/php"] --> LP
  CAT["services/catalog-service/composer.json<br/>dépôt path ../../libs/php/watchstore-common"] --> WC
  NEW["service créé par<br/>make new-service LANG=php"] -.->|"peut l'ajouter"| WC
  PY["libs/python/watchstore_common"] -.->|"mêmes règles<br/>(JWT, logs, résilience)"| WC
```

Entrant : les services PHP (aujourd'hui `services/catalog-service`) et l'image `services/catalog-service`.
Sortant : aucun appel propre ; voir le paquet pour les dépendances d'exécution (Redis, HTTP, stdout).

## 3. Structure détaillée

```
libs/php/
└── watchstore-common/
    ├── composer.json
    └── src/
        ├── AccessDenied.php
        ├── JsonLogFormatter.php
        ├── JwtVerifier.php
        ├── Principal.php
        └── ResilientClient.php
```

| Dossier | Rôle |
|---|---|
| `watchstore-common/` | Paquet Composer `watchstore/common` : [README](watchstore-common/README.md). |

## 4. Fonctionnement technique et fonctionnel

Les paquets ne sont pas publiés : chaque service les référence par un dépôt Composer de type `path`
(`symlink: false`, donc copiés dans `vendor/`). L'image PHP copie tout `libs/php` sous `/libs/php` et
réécrit le chemin relatif `../../libs/php` du `composer.json` du service avant `composer install`.

## 5. Flux de données et interactions

1. Build : `COPY libs/php /libs/php` puis `composer install` dans le service.
2. Exécution : les classes `WatchStore\Common\*` sont chargées par l'autoload du service et câblées dans
   son conteneur (`config/services.yaml`).

## 6. Démarrage et exécution

Rien à lancer. Vérification locale à travers le catalogue :

```bash
cd services/catalog-service && composer install && vendor/bin/phpstan analyse src --level=6 && vendor/bin/phpunit tests
```

La CI (`.github/workflows/ci.yml`, job `php`) se déclenche sur tout changement de `libs/php/**`.
Aucune variable d'environnement propre.

## 7. Exemples pratiques

Ajouter la bibliothèque à un nouveau service PHP créé par `make new-service NAME=notifs LANG=php ROUTE=/v1/notifs` :
copier les blocs `require` (`"watchstore/common": "*@dev"`) et `repositories` (type `path`, url
`../../libs/php/watchstore-common`) de `services/catalog-service/composer.json` dans `services/notifs/composer.json`.

| Pour… | Ouvrir |
|---|---|
| la règle de vérification des JWT | `watchstore-common/src/JwtVerifier.php` |
| le format des logs | `watchstore-common/src/JsonLogFormatter.php` |
| timeout, retry, disjoncteur | `watchstore-common/src/ResilientClient.php` |

## 8. Guide de navigation et de maintenance

- Un nouveau paquet commun irait dans un dossier frère de `watchstore-common` avec son `composer.json` ;
  il est copié automatiquement dans l'image.
- Toute évolution doit rester alignée avec `libs/python/watchstore_common`.
- Après modification : reconstruire les images des services PHP (`make restart s=catalog`).

Liens : [README parent](../README.md) · [README racine](../../README.md) · [watchstore-common](watchstore-common/README.md)
