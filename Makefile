# WatchStore : point d'entrée unique. `make help` liste les commandes.
# Prérequis : Docker avec Compose v2.20+ (pour `include`), make, openssl. Windows : WSL 2 ou Git Bash.
# Sections : installation (init, config) · démarrage par couches (up, up-stream, up-lake, up-obs, up-all, up-assistant,
#   stop, down, reset)
#   · exploitation (ps, logs, build, restart, shell, seed, backup-check) · ajout d'un service (new-service,
#   db-add-schema) · démonstrations (demo*, chaos-*, check-counts, lake-job, quality-report, restore-lake) · tests (test, gen, hooks,
#   test-e2e).
# Appelle : scripts/*.sh, data/databases/postgres/add-schema.sh, tools/chaos/*.sh, docker compose (compose.yaml + profils
#   stream, lake, obs, demo, backup, assistant). Variables lues dans .env (ports pour make urls, clés pour make test-e2e).
SHELL := /bin/bash
# Lu par make pour ses propres $(VAR) ; pas d'export global : Compose lit .env lui-même, et un export
# transmettrait les guillemets littéraux (ex. PG_SERVICE_SCHEMAS) qui priment sur .env.
-include .env
# Docker Desktop (Linux) dont le DNS interne échoue sur pecl.php.net : si un builder « watchstore-dns »
# a été créé (buildkitd.toml avec [dns] nameservers = ["1.1.1.1", "8.8.8.8"]), les builds l'utilisent.
ifneq ($(shell docker buildx inspect watchstore-dns >/dev/null 2>&1 && echo yes),)
export BUILDX_BUILDER := watchstore-dns
endif
DC := docker compose
ALL := --profile stream --profile lake --profile obs --profile demo --profile backup --profile assistant
# Le profil lake suppose stream (lake-ingest attend kafka-init) : toujours les deux ensemble.
LAKE := --profile stream --profile lake

.PHONY: help
help: ## Liste les commandes
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(firstword $(MAKEFILE_LIST)) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------- installation
init: ## Crée .env (secrets aléatoires) et les clés JWT, une seule fois
	@bash scripts/init-env.sh
config: init ## Vérifie toute la configuration sans rien démarrer
	@$(DC) $(ALL) config --quiet && echo "configuration valide"

# ---------------------------------------------------------------- démarrage par couches
# Sans --build : Compose construit seulement les images absentes, puis réutilise les existantes (démarrage en
# quelques dizaines de secondes au lieu de reconstruire 17 images). Après un git pull ou une modification du
# code : make build (tout) ou make restart s=<service> (un seul).
up: init ## Socle : bases, outils d'admin, gateway, logs, 8 services, console, boutique, données de démo
	$(DC) up -d
	@$(MAKE) --no-print-directory urls
up-stream: init ## Socle + Kafka, Debezium, Spark Structured Streaming (KPI et alertes temps réel)
	$(DC) --profile stream up -d
up-lake: init ## Socle + streaming + lake (ingestion continue, jobs batch) et cron
	$(DC) $(LAKE) up -d
up-obs: init ## Socle + Prometheus, Grafana, traces
	$(DC) --profile obs up -d
up-all: init ## TOUT : socle, streaming, lake, observabilité
	$(DC) --profile stream --profile lake --profile obs up -d
	@$(MAKE) --no-print-directory urls
up-assistant: init ## Ajoute l'assistant de la boutique (chatbot RAG : Ollama + pgvector, ~0,9 Go de RAM en plus)
	$(DC) --profile assistant up -d
	@echo "Assistant : bulle en bas à droite de http://localhost:$(or $(STOREFRONT_PORT),8090) et page /assistant."
	@echo "Premier démarrage : téléchargement des modèles (~1,3 Go), suivi avec make logs s=assistant."
stop: ## Met en pause : arrête les conteneurs sans les supprimer (make up-... les redémarre tels quels)
	$(DC) $(ALL) stop
down: ## Arrête et SUPPRIME les conteneurs et le réseau (les données, dans les volumes, sont conservées)
	$(DC) $(ALL) down
reset: ## Arrête tout et EFFACE les données (relance les scripts d'initialisation au prochain démarrage)
	$(DC) $(ALL) down -v

ps: ## État des conteneurs
	$(DC) $(ALL) ps -a
logs: ## Logs d'un service : make logs s=orders (sans s : tous)
	$(DC) $(ALL) logs -f --tail=100 $(s)
build: ## Reconstruit les images (après un git pull) ; une seule : make build s=orders
	$(DC) $(ALL) build $(s)
restart: ## Reconstruit et relance un service après modification du code : make restart s=orders
	$(DC) up -d --build --no-deps $(s)
shell: ## Terminal dans un conteneur : make shell s=orders
	$(DC) exec $(s) sh
seed: ## Rejoue les données de démonstration (idempotent)
	$(DC) up --no-deps seed-auth seed-catalog
backup-check: ## Sauvegarde PostgreSQL + MongoDB vers MinIO, restauration dans une base jetable et comptages
	$(DC) --profile backup run --rm --build backup

# ---------------------------------------------------------------- ajout d'un service
new-service: ## make new-service NAME=search LANG=python ROUTE=/v1/search [DB=nodb]
	@bash scripts/new-service.sh $(NAME) $(LANG) $(ROUTE) $(or $(DB),db)
db-add-schema: ## Schéma d'un nouveau service sur une base existante : make db-add-schema NAME=search
	@bash data/databases/postgres/add-schema.sh $(NAME)

# ---------------------------------------------------------------- démonstrations de soutenance
demo: ## Trafic simulé par les vraies API (Ctrl+C pour arrêter)
	$(DC) --profile stream --profile demo run --rm traffic-generator python generate.py --rate 2
demo-rupture: ## Rafale de ventes sur une série limitée : alerte de rupture en direct
	$(DC) --profile stream --profile demo run --rm traffic-generator python generate.py --rate 3 --burst WS-000001
demo-refus: ## Paiements refusés (carte 0000) : Saga, stock rendu
	$(DC) --profile stream --profile demo run --rm traffic-generator python generate.py --rate 1 --declined
chaos-stock: ## Service Stock arrêté 60 s : circuit breaker ouvert, statut dégradé dans Grafana
	bash tools/chaos/stop_service.sh inventory 60
chaos-spark: ## Arrêt brutal (kill -9) du driver Spark Streaming : reprise depuis les checkpoints
	bash tools/chaos/kill_spark_streaming.sh
alert-delay: ## Délai panne vers alerte (cible < 10 s) : make alert-delay s=payments m=stop|pause
	bash tools/chaos/alert_delay.sh $(or $(s),payments) $(or $(m),stop)
check-counts: ## Comptages Kafka et PostgreSQL après une reprise (exactly-once)
	$(DC) --profile stream --profile demo run --rm traffic-generator python compare_counts.py
latency-check: ## Délais de bout en bout : stock vers onglet Logistique (p95 < 5 s), prix vers boutique (< 1 min)
	$(DC) --profile stream --profile demo run --rm --build traffic-generator python latency_check.py $(if $(RUNS),--runs $(RUNS))
load-test: ## Test de charge : latences API (p50/p95/p99), intégrité de la base, quotas, EXPLAIN ANALYZE
	$(DC) --profile stream --profile demo run --rm --build traffic-generator python load_test.py $(if $(LEVELS),--levels $(LEVELS)) $(if $(DURATION),--duration $(DURATION))
lake-job: ## Lance un job du lake : make lake-job j="staging.py orders --date 2026-11-02"
	$(DC) $(LAKE) exec lake-batch ./run-job.sh $(j)
quality-report: ## Rapport de qualité du lake (consumption/quality_report) : make quality-report DAYS=30
	$(DC) $(LAKE) exec lake-batch ./run-job.sh quality_report.py $(or $(DAYS),7)
restore-lake: ## Retour à une version Delta : make restore-lake VERSION=12
	$(DC) $(LAKE) exec lake-batch ./run-job.sh time_travel_demo.py $(VERSION)

# ---------------------------------------------------------------- tests (sur la machine, hors conteneurs)
# Mêmes services que la matrice du job CI python (.github/workflows/ci.yml) : <nom du contrat>:<dossier du service>.
PY_SERVICES := auth:services/auth-service orders:services/orders-service inventory:services/stock-service \
  payments:services/payment-service dashboard:data/dashboard-api logs:services/logs-service shop:services/shop-service \
  assistant:services/assistant-service
# Modèles Pydantic générés depuis contracts/openapi/<contrat>.v1.yaml, dans le dossier schemas/ de chaque service.
MODELS := app/schemas/contract_models.py
test: ## Tests unitaires Python (services) et contrats
	@for p in $(PY_SERVICES); do (cd $${p#*:} && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q) || exit 1; done
	python ci/validate_contracts.py
# Même commande que l'étape « modèles générés à jour » du job CI python : la CI compare le résultat au fichier versionné.
# Seuls les services qui ont à la fois contracts/openapi/<contrat>.v1.yaml et $(MODELS) (dashboard n'en a pas :
# schémas en ligne seulement). Prérequis : pip install datamodel-code-generator.
gen: ## Régénère les app/schemas/contract_models.py depuis contracts/openapi (datamodel-codegen, options de la CI)
	@for p in $(PY_SERVICES); do c=$${p%%:*}; d=$${p#*:}; \
	  [ -f contracts/openapi/$$c.v1.yaml ] && [ -f $$d/$(MODELS) ] || continue; \
	  echo "contracts/openapi/$$c.v1.yaml -> $$d/$(MODELS)"; \
	  datamodel-codegen --input contracts/openapi/$$c.v1.yaml --input-file-type openapi --output $$d/$(MODELS) \
	    --output-model-type pydantic_v2.BaseModel --target-python-version 3.12 --use-annotated \
	    --custom-file-header "# Généré depuis contracts/openapi/$$c.v1.yaml par 'make gen'. Ne pas modifier à la main." || exit 1; \
	done
hooks: ## Installe les vérifications avant commit (pre-commit : gitleaks, ruff, contrats, compose)
	@command -v pre-commit >/dev/null || { echo "pre-commit absent : pipx install pre-commit (ou uv tool install pre-commit)"; exit 1; }
	pre-commit install
test-e2e: ## Parcours de bout en bout sur la pile lancée (401, 403, Saga, idempotence)
	@GATEWAY_URL=http://localhost:$(GATEWAY_PORT) SVC_WEB_API_KEY=$(SVC_WEB_API_KEY) DEMO_PASSWORD=$(DEMO_PASSWORD) pytest -q tests/e2e

urls: ## Adresses utiles
	@echo "Application        http://localhost:$(GATEWAY_PORT)   (admin@watchstore.local / DEMO_PASSWORD du .env)"
	@echo "Boutique           http://localhost:$(or $(STOREFRONT_PORT),8090)   (storefront, API shop sous /api)"
	@echo "Contrats (Swagger) http://localhost:$(SWAGGER_PORT)"
	@echo "pgAdmin            http://localhost:$(PGADMIN_PORT)"
	@echo "Mongo Express      http://localhost:$(MONGO_EXPRESS_PORT)"
	@echo "MinIO (Silo)       http://localhost:$(MINIO_CONSOLE_PORT)"
	@echo "Traefik            http://localhost:$(TRAEFIK_DASHBOARD_PORT)"
	@echo "Grafana     (obs)  http://localhost:$(GRAFANA_PORT)"
	@echo "Jaeger      (obs)  http://localhost:$(JAEGER_PORT)"
	@echo "Kafka UI    (obs)  http://localhost:$(or $(KAFKA_UI_PORT),8089)"
	@echo "Spark UI (stream)  http://localhost:$(or $(SPARK_UI_PORT),4040)"
	@echo "Assistant          http://localhost:$(or $(STOREFRONT_PORT),8090)/assistant   (profil assistant : make up-assistant)"
