"""Paquet applicatif du service Auth (Python / FastAPI), lancé par uvicorn sous le nom app.main:app.

Rôle : connexion des comptes humains, émission des JWT RS256, jetons des comptes techniques, administration des comptes.
Sous-paquets : routers (routes HTTP), services (règles métier), repositories (SQL du schéma auth), security (JWT RS256,
bcrypt, limite de tentatives Redis), core (variables d'environnement), schemas (contract_models GÉNÉRÉ depuis
contracts/openapi/auth.v1.yaml, ne pas modifier). seed.py : données de démonstration (conteneur seed-auth, python -m app.seed).
"""
