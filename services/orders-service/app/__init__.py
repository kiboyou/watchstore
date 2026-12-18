"""Paquet applicatif du service orders (Python / FastAPI), copié dans l'image par services/<service>/Dockerfile.

Point d'entrée : app.main:app (uvicorn, port 8000). schemas/contract_models.py est généré depuis
contracts/openapi/orders.v1.yaml par `make gen` : ne pas le modifier à la main (la CI le compare).
Voir README.md de ce dossier pour le rôle de chaque module.
"""
