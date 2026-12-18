# contracts/ : contrats partagés entre tous les langages

Seul dossier partagé par tous les langages. On l'écrit **avant** le code (contract-first).

| Fichier | Consommé par |
|---|---|
| `openapi/*.v1.yaml` | services Python (modèles Pydantic générés), front (types générés), Swagger UI, tests de contrat |
| `graphql/catalog.v1.graphql` | service PHP Catalogue (chargé tel quel), front, service Commandes |
| `events/event_envelope.schema.json` | producteurs (outbox Python, générateur), PySpark (temps réel et lake) |
| `logs/log_record.schema.json` | tous les services (Python, PHP), collecteur Fluent Bit, service Logs |

Validation : `make test` (qui lance `python ci/validate_contracts.py`). Changement incompatible : nouveau fichier `v2`.

## 1. Présentation et rôle

`contracts/` est la **source de vérité** de tout ce qui circule entre deux briques écrites dans des langages
différents : les API REST (OpenAPI 3.1), l'API GraphQL du catalogue, l'enveloppe des événements Kafka, le
format des lignes de log et les gabarits d'attributs des montres. Règle n° 2 du monorepo (README racine) :
on modifie d'abord `contracts/`, puis le code. Aucun service n'importe le code d'un autre : ils partagent
seulement ces fichiers.

Ce dossier ne contient **aucun code exécutable**. Il est :

- copié dans les images (`COPY contracts /contracts` dans les Dockerfile des services Python, de `services/catalog-service`, de `gateway/swagger`,
  `COPY contracts /app/contracts` dans `ui/console`) ;
- monté en lecture seule dans Swagger UI (`./contracts/openapi` dans `gateway/compose.yaml`) ;
- lu par la CI (`ci/validate_contracts.py`, `datamodel-codegen`, `graphql-inspector`, `npm run build` du front).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  C["contracts/"]
  C -->|"openapi/*.yaml : modèles Pydantic générés"| PY["services Python<br/>auth, orders, inventory,<br/>payments, logs"]
  C -->|"openapi/*.yaml : types TS générés"| FE["ui/console/<br/>scripts/gen-api.mjs"]
  C -->|"openapi/*.yaml + SDL fusionnés"| SW["Swagger UI :8083<br/>gateway/swagger"]
  C -->|"graphql : SDL chargé tel quel"| CAT["services/catalog-service (PHP)"]
  C -->|"catalog/attribute_templates.json"| CAT
  C -->|"events : enveloppe"| LIBPY["libs/python events.py<br/>(outbox)"]
  C -->|"events : enveloppe"| FL["data/spark-streaming<br/>jobs/common.py"]
  C -->|"events : enveloppe"| LK["data/lakehouse/jobs/staging.py"]
  C -->|"logs : format de log"| LOGS["libs/python logs.py<br/>libs/php JsonLogFormatter<br/>observability/fluent-bit normalize.lua"]
  CI["CI + pre-commit<br/>ci/validate_contracts.py"] -.->|"valide"| C
```

- **Dépendances entrantes** (qui l'utilise) : tous les services, le front, Spark Structured Streaming, le lake, Fluent Bit, Swagger UI, la CI.
- **Dépendances sortantes** : aucune. `contracts/` ne dépend de rien.
- **Protocoles décrits** : HTTP REST (`openapi/`), GraphQL sur HTTP (`graphql/`), messages Kafka JSON (`events/`),
  lignes JSON sur la sortie standard (`logs/`), document JSON MongoDB (`catalog/`).

## 3. Structure détaillée

```
contracts/
├── README.md
├── catalog/
│   └── attribute_templates.json      gabarits d'attributs par catégorie de montre
├── events/
│   └── event_envelope.schema.json    JSON Schema de l'enveloppe des événements Kafka
├── graphql/
│   └── catalog.v1.graphql            schéma SDL de l'API GraphQL du catalogue
├── logs/
│   └── log_record.schema.json        JSON Schema d'une ligne de log
└── openapi/
    ├── auth.v1.yaml                  service Auth
    ├── dashboard.v1.yaml             service Dashboard
    ├── inventory.v1.yaml             service Stock
    ├── logs.v1.yaml                  service Logs
    ├── orders.v1.yaml                service Commandes
    └── payments.v1.yaml              service Paiement
```

| Fichier / dossier | Rôle |
|---|---|
| `catalog/` | Gabarits des attributs obligatoires et facultatifs par catégorie (automatique, quartz, connectée, bracelet). Lu par le Catalogue PHP. Voir [catalog/README.md](catalog/README.md). |
| `events/` | Enveloppe commune de tous les événements métier publiés dans Kafka. Voir [events/README.md](events/README.md). |
| `graphql/` | Contrat GraphQL du catalogue (types, requêtes, mutations, directive `@auth`). Voir [graphql/README.md](graphql/README.md). |
| `logs/` | Format commun d'une ligne de log (ADR-020). Voir [logs/README.md](logs/README.md). |
| `openapi/` | Un contrat OpenAPI 3.1 par service REST. Voir [openapi/README.md](openapi/README.md). |

Aucun fichier de ce dossier n'est généré. En revanche, des fichiers **générés à partir** de ces contrats existent ailleurs :
`<dossier du service>/app/schemas/contract_models.py` (Pydantic), `ui/console/src/api/generated/<svc>.ts` (TypeScript, à la construction du
front), `/usr/share/nginx/html/all/watchstore.v1.json` dans l'image Swagger (fusion).

## 4. Fonctionnement technique et fonctionnel

- **Contract-first** : chaque API est décrite ici avant d'être codée. Les services Python importent les modèles générés
  (ex. `services/orders-service/app/main.py` importe `CreateOrderRequest`, `StatusChangeRequest`) ; le Catalogue construit son
  serveur GraphQL depuis le SDL (`services/catalog-service/src/GraphQL/SchemaFactory.php`, ADR-016) ; le front compile contre les
  types générés (`npm run build` = `gen:api` + `tsc --noEmit` + `vite build`).
- **Versionnement** : le suffixe `.v1` fait partie du nom. Un changement incompatible crée un fichier `v2` au lieu de
  modifier le `v1` ; les topics Kafka suivent la même règle (`watchstore.<domaine>.v1`).
- **Contrôles automatiques** :
  - `ci/validate_contracts.py` : chaque `openapi/*.yaml` passe `openapi_spec_validator.validate`, chaque
    `graphql/*.graphql` passe `graphql.build_schema` (job CI `contracts-and-secrets` et hook pre-commit `validate-contracts`) ;
  - job CI `python` : régénère `contract_models.py` avec `datamodel-codegen` et le compare (`diff -q`) au fichier versionné ;
  - pull request : `@graphql-inspector/cli diff` entre le schéma de la branche cible et celui de la PR (rupture de compatibilité) ;
  - job CI `front` : `npm ci && npm run build` (types régénérés puis vérifiés par `tsc`).
- Les deux JSON Schema (`events/`, `logs/`) ne sont **pas validés à l'exécution** : ils documentent le format que les
  bibliothèques communes produisent et que les consommateurs lisent.

## 5. Flux de données et interactions

```mermaid
flowchart TD
  E["Éditer contracts/openapi/orders.v1.yaml"] --> V["make test<br/>validate_contracts.py"]
  V --> G["datamodel-codegen<br/>services/orders-service/app/schemas/contract_models.py"]
  V --> T["npm run build (frontend)<br/>src/api/generated/orders.ts"]
  V --> S["make up : image swagger reconstruite<br/>merge_contracts.py"]
  G --> CODE["Adapter services/orders-service/app/*.py"]
  T --> UI["Adapter ui/console/src/..."]
```

À l'exécution, les contrats ne « transitent » pas : ce sont les messages et requêtes qui respectent leur format.
Exemple pour une commande : le front envoie un corps conforme à `CreateOrderRequest` (`openapi/orders.v1.yaml`) ;
Orders écrit dans `orders.outbox` un JSON conforme à `events/event_envelope.schema.json` ; Debezium le publie ;
Spark Structured Streaming (`data/spark-streaming/jobs/common.py`) et le lake (`data/lakehouse/jobs/staging.py`) le relisent ; chaque log émis en chemin suit
`logs/log_record.schema.json`.

## 6. Démarrage et exécution

Rien à démarrer. Pour vérifier les contrats sur la machine :

```bash
pip install openapi-spec-validator graphql-core pyyaml   # mêmes dépendances que la CI
python ci/validate_contracts.py                     # ou : make test (tests unitaires puis contrats)
```

Pour les voir : `make up` puis http://localhost:8083 (Swagger UI, port `SWAGGER_PORT`).

| Variable | Rôle | Défaut |
|---|---|---|
| `SWAGGER_PORT` | Port publié de Swagger UI, qui affiche les contrats OpenAPI | `8083` |
| `SWAGGER_UI_VERSION` | Version de l'image `swaggerapi/swagger-ui` | `v5.17.14` |
| `PAYMENT_LIMIT_CENTS` | Seuil de refus décrit dans `openapi/payments.v1.yaml` | `500000` |
| `JWT_ACCESS_TTL_SECONDS` | Durée du jeton décrite dans `openapi/auth.v1.yaml` (15 min) | `900` |

## 7. Exemples pratiques

```bash
# Valider tous les contrats (sortie attendue : une ligne « OK  contracts/... » par fichier, code 0)
python ci/validate_contracts.py

# Régénérer les modèles Pydantic d'un service (mêmes options que la CI ; pas de cible make pour cela)
datamodel-codegen --input contracts/openapi/orders.v1.yaml --input-file-type openapi \
  --output services/orders-service/app/schemas/contract_models.py --output-model-type pydantic_v2.BaseModel \
  --target-python-version 3.12 --use-annotated \
  --custom-file-header "# Généré depuis contracts/openapi/orders.v1.yaml par 'make gen'. Ne pas modifier à la main."

# Régénérer les types du front
cd frontend && npm run gen:api
```

| Je cherche… | Fichier à ouvrir |
|---|---|
| Le corps attendu par `POST /v1/orders` | `openapi/orders.v1.yaml`, schéma `CreateOrderRequest` |
| Les rôles autorisés sur une requête GraphQL | `graphql/catalog.v1.graphql`, directive `@auth` du champ |
| Les champs d'un événement Kafka | `events/event_envelope.schema.json` (+ `docs/FLUX.md`, section 7, pour le `payload`) |
| Les champs d'une ligne de log | `logs/log_record.schema.json` |
| Les attributs obligatoires d'une montre connectée | `catalog/attribute_templates.json`, clé `connectee` |

## 8. Guide de navigation et de maintenance

- **Ajouter une route REST** : modifier `openapi/<svc>.v1.yaml`, valider, régénérer `contract_models.py` (commande ci-dessus),
  coder la route, puis `npm run gen:api` côté front. Sans régénération, le job CI `python` échoue sur `diff -q`.
- **Ajouter un service** : déposer `openapi/<nom>.v1.yaml` ; Swagger UI l'affiche seul (`gateway/swagger/contracts-entrypoint.sh`
  liste les fichiers présents). Pour le front, ajouter son nom dans `ui/console/scripts/gen-api.mjs`.
- **Modifier le GraphQL** : n'ajouter que des champs facultatifs dans `v1` ; `graphql-inspector` signale les ruptures en PR.
  Les commentaires de ce fichier sont des `#` (jamais de chaîne `"""..."""` ajoutée sans raison : elle devient une description du schéma).
- **Ajouter une catégorie de montre** : un gabarit dans `catalog/attribute_templates.json`, une valeur dans l'enum `Category`
  et un type d'attributs dans l'union `ProductAttributes` du GraphQL, puis le formulaire `ui/console/src/components/ProductForm.tsx`.
- **Erreurs fréquentes** : `ERR contracts/openapi/x.yaml` en CI (YAML ou OpenAPI invalide : lancer le script en local) ;
  `diff -q` en échec dans le job `python` (modèles non régénérés) ; `tsc` en échec dans le job `front` (le code du front ne
  suit pas le contrat).
- **Piège** : la cible `make gen` citée dans l'en-tête des fichiers générés n'existe pas dans le `Makefile` ; utiliser la
  commande `datamodel-codegen` ci-dessus.

---
Liens : [README parent](../README.md) · [catalog/](catalog/README.md) · [events/](events/README.md) ·
[graphql/](graphql/README.md) · [logs/](logs/README.md) · [openapi/](openapi/README.md)
