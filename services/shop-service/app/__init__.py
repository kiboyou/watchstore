"""Paquet applicatif de la boutique (Python / FastAPI), lancé par uvicorn sous le nom app.main:app.

Rôle : API publique du navigateur sous /api (catalogue, comptes clients, commande et paiement, suivi).
Sous-paquets : routers (routes HTTP), services (règles métier), clients (Catalog, Inventory, Orders, Dashboard),
repositories (SQL du schéma shop), security (scrypt, limite de débit), core (variables d'environnement), schemas (entrées
Pydantic et contract_models GÉNÉRÉ depuis contracts/openapi/shop.v1.yaml, ne pas modifier).
"""
