"""Erreurs métier propres au service Commandes.

Entrées : levées par repositories/order_repository.py.
Sorties : IdempotencyConflict, interceptée par services/saga.py (rejeu de la réponse figée ou 409 IDEMPOTENCY_IN_PROGRESS).
Le format d'erreur HTTP commun {code, message, trace_id} (ApiError et ses handlers) vient de watchstore_common.errors,
  installé par create_app : il n'est pas redéfini ici.
"""


class IdempotencyConflict(Exception):
    """La clé d'idempotence a été enregistrée par une requête concurrente."""
