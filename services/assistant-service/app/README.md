# services/assistant-service/app

Code de l'assistante, rangé en couches comme les autres services Python (voir [`../README.md`](../README.md)).

| Dossier | Rôle |
|---|---|
| `main.py` | application FastAPI (`create_app`), lifespan, tâche de fond : modèles, indexation périodique |
| `core/` | `config.py` : variables d'environnement |
| `routers/` | `assistant.py` : `/api/assistant/status`, `/api/assistant/chat` (Server-Sent Events) |
| `schemas/` | `chat.py` (corps de requête) ; `contract_models.py` généré par `make gen` (non importé) |
| `services/` | `indexer.py` (FAQ + catalogue -> pgvector), `intents.py` (règles), `chat_service.py` (RAG + génération) |
| `clients/` | `ollama_client.py`, `shop_client.py` |
| `repositories/` | `chunks_repository.py` : upsert, purge, recherche hybride (pgvector + texte intégral, RRF) |
| `security/` | `rate_limit.py` : questions par adresse IP |
| `knowledge/` | base de connaissances en Markdown : une section `##` = un passage indexé |
