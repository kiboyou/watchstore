# gateway/swagger

## 1. Présentation et rôle

Documentation interactive des API (Swagger UI, http://localhost:8083) : une page « Toutes les API » fusionnée,
affichée par défaut, puis chaque contrat OpenAPI de `contracts/openapi/` séparément. Conteneur `swagger-ui`
(image construite `watchstore/swagger-ui:dev`, base `swaggerapi/swagger-ui:${SWAGGER_UI_VERSION}` = v5.17.14,
socle, `gateway/compose.yaml`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  C["contracts/openapi/*.yaml<br/>contracts/graphql/*.graphql"] -->|"COPY au build"| M["merge_contracts.py<br/>(étape merge du Dockerfile)"]
  M -->|"/all/watchstore.v1.json"| IMG["image watchstore/swagger-ui"]
  C -->|"montage /usr/share/nginx/html/contracts"| E["contracts-entrypoint.sh"]
  IMG --> E -->|"URLS, nginx"| U["Navigateur :8083"]
  U -->|"Try it out : http://localhost:8080/v1"| TR["Traefik"]
```

Construction : `gateway/swagger/Dockerfile` (contexte = racine) copie `contracts/` et `merge_contracts.py`,
exécute la fusion avec PyYAML, puis copie le JSON dans l'image Swagger UI. Exécution : `contracts/openapi` monté
sur `/usr/share/nginx/html/contracts:ro`, `contracts-entrypoint.sh` monté sur `/contracts-entrypoint.sh:ro`.

## 3. Structure détaillée

```
gateway/swagger/
├── contracts-entrypoint.sh
└── merge_contracts.py
```

| Fichier | Quand | Rôle |
|---|---|---|
| `merge_contracts.py` | construction de l'image | fusionne tous les contrats en un OpenAPI 3.1 (`watchstore.v1.json`) |
| `contracts-entrypoint.sh` | démarrage du conteneur (point d'entrée) | construit `URLS` (liste des contrats présents) puis lance l'entrypoint de l'image et nginx |

## 4. Fonctionnement technique et fonctionnel

**`merge_contracts.py <contracts> <sortie>`** :
- chaque `contracts/openapi/*.yaml` devient un groupe (tag) nommé d'après `info.title` sans « WatchStore » ni « API » ;
- composants homonymes mais différents : renommés avec le préfixe du service (ex. `OrdersUnauthorized`) et
  références `$ref` réécrites ;
- la sécurité globale d'un contrat est recopiée sur chaque opération (pas de sécurité globale = routes publiques,
  cas d'Auth) ;
- chaque `contracts/graphql/*.graphql` devient `POST /<nom>/graphql` avec le schéma SDL en description ;
- serveur unique `http://localhost:8080/v1` (gateway) ; arrêt si un chemin est défini dans deux contrats.

**`contracts-entrypoint.sh`** : si `/usr/share/nginx/html/all/watchstore.v1.json` existe, il est mis en tête
(`URLS_PRIMARY_NAME="Toutes les API"`), puis un élément par `*.yaml` présent ; `cd /` puis
`exec /docker-entrypoint.sh nginx -g "daemon off;"`.

## 5. Flux de données et interactions

Entrées : `contracts/` (source de vérité, règle « contrats d'abord »). Sorties : page Swagger ; les appels « Try it
out » partent vers Traefik avec le jeton collé dans *Authorize* (obtenu par `POST /auth/login`).

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `SWAGGER_UI_VERSION` | image de base | `v5.17.14` |
| `PYTHON_VERSION` | image de l'étape de fusion | `3.12` |
| `SWAGGER_PORT` | port hôte (port 8080 du conteneur) | `8083` |

```bash
make up                                  # construit l'image (fusion) et démarre swagger-ui
docker compose up -d --build swagger-ui  # après modification d'un contrat, pour régénérer « Toutes les API »
# Fusion à la main, hors Docker
python gateway/swagger/merge_contracts.py contracts /tmp/watchstore.v1.json
```

## 7. Exemples pratiques

```bash
python gateway/swagger/merge_contracts.py contracts /tmp/watchstore.v1.json
# /tmp/watchstore.v1.json : 38 routes, 7 groupes   (état des contrats au 04/11/2026)
curl -s http://localhost:8083/all/watchstore.v1.json | python3 -c 'import sys,json; print(len(json.load(sys.stdin)["paths"]))'
```

## 8. Guide de navigation et de maintenance

- Nouveau contrat : déposer `contracts/openapi/<nom>.v1.yaml` ; il apparaît seul dans la liste (montage) ; la page
  fusionnée demande une reconstruction de l'image.
- Pièges : un chemin dupliqué entre deux contrats fait échouer la construction de l'image ; la liste unitaire est
  lue au démarrage du conteneur (redémarrer `swagger-ui` après ajout d'un fichier).
- Logs : `docker compose logs swagger-ui` ; erreurs de fusion dans la sortie de `docker compose build swagger-ui`.

## 9. Image Docker

Le conteneur `swagger-ui` (`gateway/compose.yaml`, socle, `http://localhost:8083`) est construit par
`gateway/swagger/Dockerfile` (contexte de build = racine du dépôt). Tag produit : `watchstore/swagger-ui:dev`.

```mermaid
flowchart LR
  CON["contracts/"] -->|"COPY au build"| MERGE["étape merge<br/>merge_contracts.py"]
  MERGE -->|"watchstore.v1.json"| UI["swaggerapi/swagger-ui"]
  CON -->|"volume :ro au démarrage<br/>contracts/openapi"| UI
  EP["contracts-entrypoint.sh"] -->|"URLS"| UI
  NAV["Navigateur :8083"] --> UI
```

| Étape | Contenu |
|---|---|
| `merge` | `python:${PYTHON_VERSION}-slim`, `pyyaml==6.0.2` : `python /merge_contracts.py /contracts /out/watchstore.v1.json` |
| finale | `swaggerapi/swagger-ui:${SWAGGER_UI_VERSION}` : le JSON fusionné est copié dans `/usr/share/nginx/html/all/` |

- La fusion est faite **au build** : un contrat modifié n'apparaît dans « Toutes les API » qu'après
  `docker compose build swagger-ui`.
- Les contrats individuels sont **montés** au démarrage (`./contracts/openapi` en lecture seule) : un simple
  redémarrage suffit.

| Variable | Rôle | Défaut |
|---|---|---|
| `SWAGGER_UI_VERSION` | image Swagger UI | `v5.17.14` |
| `PYTHON_VERSION` | étape de fusion | `3.12` |
| `SWAGGER_PORT` | port publié | `8083` |

```bash
docker compose up -d --build swagger-ui
curl -s http://localhost:8083/all/watchstore.v1.json | python3 -c 'import sys,json; print(len(json.load(sys.stdin)["paths"]))'
```

Échec de build = contrat YAML invalide (vérifier avec `make test`).

---
Parent : [infra](../README.md)
