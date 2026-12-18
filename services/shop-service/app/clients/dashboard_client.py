"""État de fraude d'un client : GET /v1/fraud/customers/{id} du Dashboard (alertes du job temps réel fraud_detection, scope fraud:read).

Entrées : ResilientClient « dashboard » (app.state.dashboard), identifiant client.
Sortie : True seulement si le Dashboard répond 200 avec blocked=true (Dashboard indisponible : le client n'est pas bloqué).
"""


async def is_blocked(dashboard, cid: str) -> bool:
    fraud = await dashboard.request("GET", f"/v1/fraud/customers/{cid}", idempotent=True)
    return fraud.status_code == 200 and bool(fraud.json().get("blocked"))
