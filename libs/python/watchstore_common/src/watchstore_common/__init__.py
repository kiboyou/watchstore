"""Briques communes aux services Python. Règle : rien de métier ici, seulement du transverse.

Paquet watchstore_common (distribution watchstore-common), installé dans l'image docker/images/python et en mode
éditable pour les tests locaux. Utilisé par orders, inventory, payments, auth, dashboard et logs.
Modules : app_factory (création de l'application FastAPI), errors (format {code, message, trace_id}), logs (logs JSON),
telemetry (/metrics, /healthz, traces OTLP), security (JWT RS256 et rôles), service_token (jeton de compte technique),
resilience (client HTTP avec retry, disjoncteur, bulkhead), events (enveloppe d'événement et outbox), periodic (tâches de fond).
Ce fichier n'exporte rien : on importe chaque module explicitement (from watchstore_common.security import require_role).
"""
