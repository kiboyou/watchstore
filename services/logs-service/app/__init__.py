"""Paquet applicatif du service Logs (Python / FastAPI), lancé par uvicorn sous le nom app.main:app.

Rôle : recherche sûre dans Loki (logs de tout le système) et journal d'audit chaîné (schéma PostgreSQL audit).
Sous-paquets : routers (routes /v1/logs et /v1/audit), services (LogQL validé, recherche, chaîne de hachage, audit),
clients (Loki, consommateur Kafka watchstore.audit.v1), repositories (SQL de audit.events), security (rôle admin, masquage),
core (variables d'environnement), schemas (contract_models GÉNÉRÉ depuis contracts/openapi/logs.v1.yaml, ne pas modifier).
"""
