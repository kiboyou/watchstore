"""Appels aux services internes (équivalent des client Spring Boot), tous par ResilientClient (retry, disjoncteur,
bulkhead) avec le jeton du compte technique svc-web : catalog_client.py (GraphQL), inventory_client.py (stock),
orders_client.py (clients et commandes), dashboard_client.py (état de fraude). Clients créés par le lifespan de main.py.
"""
