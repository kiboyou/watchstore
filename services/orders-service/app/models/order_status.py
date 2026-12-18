"""Machine à états des changements manuels de statut d'une commande (l'« entity » Order côté statut).

Entrées : statut courant et statut demandé (PATCH /v1/orders/{id}/status, via repositories/order_repository.py).
Sorties : MANUAL_TRANSITIONS (statut -> statuts autorisés) ; check_transition lève ApiError 409 INVALID_STATUS_TRANSITION.
Règles : pending, paid, payment_failed sont posés par la Saga ou la réconciliation, jamais à la main ;
  annulation manuelle seulement avant l'expédition, le remboursement reste à faire (refund_required).
  Les tables elles-mêmes sont décrites en SQL dans data/databases/postgres/sql/01_orders.sql.
"""
from watchstore_common.errors import ApiError

# Machine à états des changements manuels (PATCH /v1/orders/{id}/status).
# pending, paid, payment_failed sont posés par la Saga ou la réconciliation, jamais à la main.
# Annulation manuelle : seulement avant l'expédition ; le remboursement reste à faire (refund_required).
# shipped et delivered ne sont JAMAIS manuels : shipped quand la logistique confie la commande à un livreur,
# delivered quand le livreur valide avec le code du client (services/delivery_service.py).
MANUAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "paid": frozenset({"preparing", "cancelled"}),
    "preparing": frozenset({"cancelled"}),
}


def check_transition(from_status: str, to_status: str) -> None:
    """Règle pure, testée unitairement : 409 INVALID_STATUS_TRANSITION si le passage est interdit."""
    if to_status not in MANUAL_TRANSITIONS.get(from_status, frozenset()):
        allowed = sorted(MANUAL_TRANSITIONS.get(from_status, frozenset()))
        hint = {"shipped": " ; pour expédier, confiez la commande à un livreur (onglet Livraisons)",
                "delivered": " ; seul le livreur valide la livraison, avec le code du client"}.get(to_status, "")
        raise ApiError(409, "INVALID_STATUS_TRANSITION",
                       f"Transition {from_status} -> {to_status} interdite (autorisées : {', '.join(allowed) or 'aucune'}){hint}")
