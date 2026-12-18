# .github/workflows/ : intégration continue (GitHub Actions)

## 1. Présentation et rôle

Le fichier `ci.yml` (ajouté par la tâche T03 du planning) est l'unique workflow du dépôt. Il vérifie à chaque push et
pull request : lint, recherche de secrets, validation des contrats, puis tests **du seul langage dont le dossier (ou un
contrat) a changé**, et enfin un parcours de bout en bout sur la pile Docker réelle après un push sur `main` ou
`develop`.

Principes :

- **Contrats d'abord** : le job `contracts-and-secrets` conditionne les jobs `python`, `php` et `front`.
- **Monorepo sélectif** : `dorny/paths-filter` évite de tester Spark quand seul le front a changé.
- **Même outillage qu'en local** : les vérifications rapides existent aussi en pre-commit (`.pre-commit-config.yaml`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  EV["push main/develop<br/>ou pull_request"] --> CH["changes<br/>(paths-filter)"]
  EV --> CS["contracts-and-secrets"]
  EV --> LP["log-pipeline"]
  CH --> PY["python (matrice 6 services)"]
  CS --> PY
  CH --> PHP["php (catalog)"]
  CS --> PHP
  CH --> JV["streaming (Spark)"]
  CH --> LK["lake"]
  CH --> FR["front"]
  CS --> FR
  CS --> E2E["e2e (push seulement)"]
  LP --> E2E
  PY --> E2E
  PHP --> E2E
  JV --> E2E
  LK --> E2E
  FR --> E2E
```

Le workflow lit tout le dépôt : `contracts/`, `services/`, `libs/`, `data/spark-streaming/`, `data/dashboard-api/`, `data/lakehouse/`, `ui/console/`,
`observability/fluent-bit/`, `ci/`, `scripts/init-env.sh`, `Makefile`, `docker-compose.yml`.

## 3. Structure détaillée

```
.github/workflows/
├── README.md
└── ci.yml
```

| Fichier | Rôle |
|---|---|
| `ci.yml` | Workflow `ci` : 9 jobs (`changes`, `contracts-and-secrets`, `python`, `php`, `log-pipeline`, `streaming`, `lake`, `front`, `e2e`). |

## 4. Fonctionnement technique et fonctionnel

**Déclencheurs** : `push` sur `main` et `develop` ; toute `pull_request`.
**Permissions** : `contents: read`, `pull-requests: read` (sans ce dernier, `paths-filter` et `gitleaks` échouent en
403 sur une PR).

**Filtres `changes`** (sorties utilisées par les autres jobs) :

| Sortie | Chemins qui la déclenchent |
|---|---|
| `python` | `contracts/**`, `services/{orders,stock,payment,auth,logs,shop}-service/**`, `data/dashboard-api/**`, `libs/python/**` |
| `php` | `contracts/**`, `services/catalog-service/**`, `libs/php/**`, `data/databases/mongo/seed/**` |
| `streaming` | `data/spark-streaming/**`, `contracts/events/**` |
| `lake` | `data/lakehouse/**`, `contracts/events/**` |
| `front` | `contracts/**`, `ui/console/**` |

**Jobs** :

| Job | `needs` / condition | Ce qu'il vérifie |
|---|---|---|
| `changes` | toujours | Calcule les sorties ci-dessus avec `dorny/paths-filter@v3`. |
| `contracts-and-secrets` | toujours | `gitleaks/gitleaks-action@v2` sur tout l'historique (`fetch-depth: 0`) ; `pip install openapi-spec-validator graphql-core pyyaml jsonschema` puis `python ci/validate_contracts.py` (OpenAPI, GraphQL, JSON Schema) ; sur une PR, `@graphql-inspector/cli diff` entre `contracts/graphql/catalog.v1.graphql` de la branche cible et celui de la PR (échoue sur un changement incompatible). |
| `python` | `changes`, `contracts-and-secrets` ; si `python == 'true'` | Matrice `include: {contract, dir}` à 7 entrées (`orders` → `services/orders-service`, `inventory` → `services/stock-service`, `payments` → `services/payment-service`, `dashboard` → `data/dashboard-api`, `auth`, `logs`, `shop` → `services/<nom>-service`), Python 3.12 : installe `libs/python/watchstore_common` et le `requirements.txt` de `<dir>` ; régénère les modèles avec `datamodel-codegen` depuis `contracts/openapi/<contract>.v1.yaml` (même commande que `make gen`) et compare à `<dir>/app/schemas/contract_models.py` (`diff -q`) ; `ruff check` du service et de `libs/python` ; `pytest -q` (code 5 = aucun test, accepté). |
| `php` | `changes`, `contracts-and-secrets` ; si `php == 'true'` | Matrice `catalog` (PHP 8.3, extensions mongodb, redis, pdo_pgsql) : `composer install`, PHPStan niveau 6 sur `src`, PHPUnit sur `tests`. |
| `log-pipeline` | toujours | `fluent-bit --dry-run` (image `fluent/fluent-bit:3.1.9`) sur `observability/fluent-bit/fluent-bit.conf` ; `bash scripts/init-env.sh` puis `docker compose --profile stream --profile lake --profile obs --profile demo --profile backup config --quiet` (mêmes profils que `ALL` du `Makefile` et le hook pre-commit). |
| `streaming` | `changes` ; si `streaming == 'true'` | Python 3.11 + Java 17 ; `pip install pyspark==3.5.2 prometheus-client pyyaml pytest ruff` ; `ruff check data/spark-streaming` puis `pytest -q` dans `data/spark-streaming/`. |
| `lake` | `changes` ; si `lake == 'true'` | Python 3.11 + Java 17 ; `pyspark==3.5.2`, `delta-spark==3.2.0` ; `ruff check data/lakehouse` puis `pytest -q` dans `data/lakehouse/`. |
| `front` | `changes`, `contracts-and-secrets` ; si `front == 'true'` | Node 22 : `npm ci && npm run build` dans `ui/console/` (génère les types depuis `contracts/` puis vérifie avec `tsc`). |
| `e2e` | tous les jobs précédents ; `always() && push && aucun needs en failure/cancelled` | `HOST_UID=$(id -u) make up` (le runner n'a pas l'uid 1000 ; sans cela `auth` ne lit pas la clé JWT en `chmod 600`), `pip install pytest httpx`, 60 s d'attente, `make test-e2e`, puis `docker compose logs --tail=200` dans tous les cas. Un job sauté (`skipped`) ne bloque pas `e2e`. |

## 5. Flux de données et interactions

1. Un commit arrive (push ou PR).
2. `changes`, `contracts-and-secrets` et `log-pipeline` démarrent en parallèle.
3. Les jobs de langage démarrent selon les sorties de `changes` (et, pour Python, PHP et front, après la validation des
   contrats).
4. Sur un push vers `main` ou `develop`, `e2e` démarre la pile (`make up` → `scripts/init-env.sh` crée `.env` et les
   clés) et lance `tests/e2e/`.
5. Le résultat apparaît sur la PR ; la règle de `CONTRIBUTING.md` est de ne fusionner qu'avec une CI verte.

## 6. Démarrage et exécution

Pas de secret de dépôt à configurer : seul `GITHUB_TOKEN` (fourni par GitHub) est passé à gitleaks. Les secrets de la
pile e2e sont générés à la volée par `scripts/init-env.sh`.

| Variable | Rôle | Défaut |
|---|---|---|
| `GITHUB_TOKEN` | Accès de gitleaks à la PR | fourni par GitHub Actions |
| `HOST_UID` | uid utilisé par le conteneur `auth` (`services/auth-service/compose.yaml`) | `1000` ; `$(id -u)` dans le job `e2e` |
| `JWT_PUBLIC_KEY_PATH` | Clé publique pour les tests unitaires Python | `/dev/null` dans le job `python` |

Reproduire en local :

| Job | Commande locale |
|---|---|
| `contracts-and-secrets` | `python ci/validate_contracts.py` ; `gitleaks detect` ; `pre-commit run --all-files` |
| `python` | `make test` (tous les services de `PY_SERVICES` + contrats), `make gen` (modèles) ou `cd services/<s> && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q` ; `ruff check services/<s> libs/python` |
| `php` | `cd services/catalog-service && composer install && vendor/bin/phpstan analyse src --level=6 && vendor/bin/phpunit tests` |
| `log-pipeline` | `make config` |
| `streaming` | `ruff check data/spark-streaming && cd data/spark-streaming && pytest -q` |
| `lake` | `ruff check lake && cd lake && pytest -q` |
| `front` | `cd frontend && npm ci && npm run build` |
| `e2e` | `make up` puis `make test-e2e` |

Les vérifications rapides avant commit s'installent avec `make hooks` (gitleaks, ruff, contrats, compose, YAML, JSON).

## 7. Exemples pratiques

- Une PR qui ne touche que `ui/console/` lance `changes`, `contracts-and-secrets`, `log-pipeline` et `front` ; `python`,
  `php`, `streaming`, `lake` sont `skipped` ; `e2e` ne tourne pas (PR).
- Une PR qui modifie `contracts/openapi/orders.v1.yaml` sans régénérer `services/orders-service/app/schemas/contract_models.py` échoue à
  l'étape « Les modèles générés sont à jour avec le contrat » du job `python (orders)`.
- Retirer un champ du schéma GraphQL fait échouer l'étape `graphql-inspector diff` (changement incompatible : créer un
  `v2`).
- Lancer le workflow à la main : il n'a pas de `workflow_dispatch` ; pousser un commit ou rouvrir la PR.

## 8. Guide de navigation et de maintenance

- **Nouveau service Python** : l'ajouter à la matrice `python`, à son filtre `paths-filter` et à `PY_SERVICES` du
  `Makefile` (`make test`, `make gen`).
- **Nouveau service PHP** : l'ajouter à la matrice `php` et au filtre `php`.
- **Nouveau langage ou module** : une sortie dans `changes` + un job conditionné, puis l'ajouter aux `needs` de `e2e`.
- **Versions** : Python 3.12 (services), 3.11 (lake), PHP 8.3, Java 17, Node 22, Fluent Bit 3.1.9 (à aligner avec
  `FLUENT_BIT_VERSION` de `.env.example`).
- Logs d'un échec : onglet Actions de GitHub ; pour `e2e`, la dernière étape affiche les 200 dernières lignes de logs
  de chaque conteneur.
- Modèles générés : en cas d'échec de `diff -q`, lancer `make gen` (même commande) et versionner le résultat.
- Pièges connus :
  - `contracts/openapi/dashboard.v1.yaml` n'a que des schémas en ligne : `datamodel-codegen` ne trouve aucun modèle et
    échoue, la comparaison est sautée pour `python (dashboard)`. Ajouter un schéma sous `components/schemas` imposerait
    de générer et versionner `data/dashboard-api/app/schemas/contract_models.py` (sinon `diff -q` échoue sur le fichier absent) ;
  - un échec de `datamodel-codegen` est ignoré (`|| exit 0`) : la comparaison n'a alors pas lieu.

---
Liens : [README parent](../README.md) · [README racine](../../README.md) · [CONTRIBUTING.md](../../CONTRIBUTING.md)
