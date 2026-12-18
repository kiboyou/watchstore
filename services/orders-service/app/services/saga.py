"""Saga orchestrée de création de commande (ADR-012). Voir docs/diagrams/saga.png.

1. Prix au Catalogue (lecture, idempotente)       2. Commande pending (transaction locale)
3. Réservation au Stock (Idempotency-Key)         4. Paiement (Idempotency-Key)
5a. Payé : confirmer la réservation               5b. Refusé : compensation, libérer la réservation

Réconciliation (reconcile_pending, tâche de fond) : reprend les commandes restées pending (crash, confirm en échec)
en rejouant les MÊMES étapes idempotentes (mêmes Idempotency-Key) puis finalise comme la Saga.
Idempotence de POST /v1/orders : la réponse finale (code + corps) est figée avec le dernier changement de statut.

Entrées : Idempotency-Key + CreateOrderRequest (routers/orders.py) ; trois ResilientClient (clients/service_clients.py).
Sorties : SagaResult (code HTTP 201, 202 ou 402 + corps) ou ApiError (409, 422, 502, 503) ; transitions de statut
  écrites par repositories/order_repository.py (outbox order_* dans la même transaction). Un 4xx inattendu d'Inventory (autre que 409)
  ou de Payments (autre que 402) donne 502 UNEXPECTED_RESPONSE figé : commande cancelled
  (inventory_unexpected_response) ou payment_failed après libération de la réservation (payment_unexpected_response).
Appels : POST /v1/catalog/graphql (productsByIds), POST /v1/reservations (Idempotency-Key resa-<order_id>),
  POST /v1/payments (Idempotency-Key pay-<order_id> ; corps order_id, amount_cents, customer_id et le bloc payment
  sans ses champs vides : method, card_last4, card_fingerprint, stripe_payment_method), POST /v1/reservations/{id}/confirm
  | release, GET /v1/payments.
"""
import hashlib
import json
import logging
from dataclasses import dataclass
from uuid import UUID

from watchstore_common.errors import ApiError, current_trace_id
from watchstore_common.logs import log

from ..repositories import order_repository as repo
from ..schemas.contract_models import CreateOrderRequest

logger = logging.getLogger("orders.saga")

PRODUCTS_QUERY = """query($ids:[ID!]!){ productsByIds(productIds:$ids){ productId name status currentPrice { cents } } }"""
RECONCILE_LOCK = 0x5741_0001   # verrou consultatif : un seul réplica réconcilie à la fois


@dataclass
class SagaResult:
    order_id: UUID
    http_status: int
    body: dict
    replayed: bool = False


def _error(code: str, message: str) -> dict:
    return {"code": code, "message": message, "trace_id": current_trace_id()}


class OrderSaga:
    def __init__(self, pool, catalog, inventory, payments):
        self.pool, self.catalog, self.inventory, self.payments = pool, catalog, inventory, payments

    async def run(self, idem_key: str, req: CreateOrderRequest) -> SagaResult:
        request_hash = hashlib.sha256(req.model_dump_json().encode()).hexdigest()
        if (seen := await self._replay(idem_key, request_hash)) is not None:   # idempotence : même clé, même réponse
            return seen

        lines = await self._priced_lines(req)                                   # étape 1 (rien n'est créé si elle échoue)
        total = sum(ln["unit_price_cents"] * ln["quantity"] for ln in lines)
        async with self.pool.acquire() as conn:                                 # étape 2
            try:
                order = await repo.create_pending_order(conn, idem_key=idem_key, request_hash=request_hash,
                                                        customer_id=req.customer_id, lines=lines, total_cents=total,
                                                        shipping=req.shipping.model_dump() if req.shipping else None)
            except repo.IdempotencyConflict:                                    # requête concurrente avec la même clé
                return await self._replay(idem_key, request_hash) or _raise_in_progress()
        oid = order["order_id"]

        try:                                                                    # étape 3
            r = await self._reserve(oid, lines)
        except ApiError as e:
            await self._finish(oid, "cancelled", "inventory_unavailable", "order_cancelled", e.status, error=_error(e.code, e.message))
            raise
        if r.status_code == 409:
            err = ApiError(409, "INSUFFICIENT_STOCK", "Stock insuffisant pour au moins une montre")
            await self._finish(oid, "cancelled", "insufficient_stock", "order_cancelled", 409, error=_error(err.code, err.message))
            raise err
        if r.status_code not in (200, 201):                                     # 4xx inattendu (scope, validation...) : rien n'est réservé
            err = _unexpected("inventory", r.status_code)
            await self._finish(oid, "cancelled", "inventory_unexpected_response", "order_cancelled", 502, error=_error(err.code, err.message))
            raise err
        reservation_id = UUID(r.json()["reservation_id"])

        try:                                                                    # étape 4
            p = await self.payments.request("POST", "/v1/payments", idempotent=True,
                                            headers={"Idempotency-Key": f"pay-{oid}"},
                                            json={"order_id": str(oid), "amount_cents": total, "customer_id": str(req.customer_id),
                                                  **req.payment.model_dump(mode="json", exclude_none=True)})
        except ApiError as e:
            await self._compensate(oid, reservation_id, "payment_unavailable", e.status, error=_error(e.code, e.message))
            raise
        if p.status_code == 402:                                                # étape 5b
            body = await self._compensate(oid, reservation_id, p.json().get("refusal_reason", "refused"), 402)
            return await self._result(oid, idem_key, request_hash, 402, body)
        if p.status_code not in (200, 201):                                     # 4xx inattendu : rien n'est débité, on compense
            err = _unexpected("payments", p.status_code)
            await self._compensate(oid, reservation_id, "payment_unexpected_response", 502, error=_error(err.code, err.message))
            raise err

        payment_id = UUID(p.json()["payment_id"])
        try:                                                                    # étape 5a
            await self.inventory.request("POST", f"/v1/reservations/{reservation_id}/confirm", idempotent=True)
        except ApiError:
            # Paiement capturé mais Stock injoignable : la commande reste pending, la réconciliation la finalisera.
            log(logger, logging.WARNING, "confirm_deferred", order_id=str(oid), reservation_id=str(reservation_id), payment_id=str(payment_id))
            async with self.pool.acquire() as conn:
                await repo.attach_ids(conn, oid, reservation_id=reservation_id, payment_id=payment_id)
                body = await repo.load_order(conn, oid)
                await repo.save_response(conn, oid, 202, body)
            return SagaResult(oid, 202, body)
        body = await self._finish(oid, "paid", "payment_captured", "order_paid", 201, reservation_id=reservation_id, payment_id=payment_id)
        return await self._result(oid, idem_key, request_hash, 201, body)

    # ---- réconciliation ---------------------------------------------------------------------------------------

    async def reconcile_pending(self, older_than_s: float, batch_size: int) -> int:
        """Un passage : reprend au plus batch_size commandes pending plus vieilles que older_than_s.
        older_than_s doit dépasser la durée maximale d'une Saga et rester inférieur au TTL des réservations (15 min)."""
        done = 0
        async with self.pool.acquire() as lock_conn:
            if not await lock_conn.fetchval("SELECT pg_try_advisory_lock($1)", RECONCILE_LOCK):
                return 0                                       # un autre réplica s'en occupe
            try:
                for oid in await repo.stale_pending_orders(lock_conn, older_than_s, batch_size):
                    try:
                        outcome = await self.reconcile(oid)
                        done += 1
                        log(logger, logging.INFO, "order_reconciled", order_id=str(oid), outcome=outcome)
                    except Exception as exc:  # noqa: BLE001  (une commande en échec n'empêche pas les suivantes)
                        log(logger, logging.WARNING, "order_reconcile_failed", order_id=str(oid), error=type(exc).__name__, detail=str(exc)[:300])
            finally:
                await lock_conn.execute("SELECT pg_advisory_unlock($1)", RECONCILE_LOCK)
        return done

    async def reconcile(self, oid: UUID) -> str:
        """Finalise une commande pending. Toute erreur d'un service appelé interrompt : nouvel essai au passage suivant."""
        async with self.pool.acquire() as conn:
            lines = await repo.order_lines(conn, oid)
        r = _expect(await self.payments.request("GET", "/v1/payments", idempotent=True, params={"order_id": str(oid)}), 200)
        payments = r.json()["items"]
        captured = next((x for x in payments if x["status"] == "captured"), None)
        refused = next((x for x in payments if x["status"] == "refused"), None)

        # Rejeu de l'étape 3 (même Idempotency-Key) : renvoie la réservation existante, ou en crée une si la Saga
        # s'est arrêtée avant ; elle est alors aussitôt libérée ci-dessous faute de paiement.
        r = _expect(await self._reserve(oid, lines), 200, 201, 409)
        reservation = None if r.status_code == 409 else r.json()
        reservation_id = UUID(reservation["reservation_id"]) if reservation else None

        if captured:
            payment_id = UUID(captured["payment_id"])
            status = "missing"
            if reservation_id:                                                    # rejeu de l'étape 5a (idempotent)
                c = _expect(await self.inventory.request("POST", f"/v1/reservations/{reservation_id}/confirm", idempotent=True), 200)
                status = c.json()["status"]
            if status == "confirmed":
                await self._finish(oid, "paid", "reconciled_payment_captured", "order_paid", 201,
                                   reservation_id=reservation_id, payment_id=payment_id)
                return "paid"
            # Réservation expirée ou libérée avant la reprise : la montre n'est plus garantie, il faut rembourser.
            log(logger, logging.ERROR, "refund_required", category="audit", order_id=str(oid), payment_id=str(payment_id),
                reservation_id=str(reservation_id), reservation_status=status)
            await self._finish(oid, "cancelled", "reservation_lost_refund_required", "order_cancelled", 409,
                               error=_error("RESERVATION_EXPIRED", "Réservation expirée avant la finalisation : commande annulée, remboursement à effectuer"),
                               reservation_id=reservation_id, payment_id=payment_id)
            return "cancelled_refund_required"

        if reservation_id is None:                                               # comme l'étape 3 en échec
            await self._finish(oid, "cancelled", "insufficient_stock", "order_cancelled", 409,
                               error=_error("INSUFFICIENT_STOCK", "Stock insuffisant pour au moins une montre"))
            return "cancelled"
        if refused:                                                              # comme l'étape 5b
            await self._compensate(oid, reservation_id, refused.get("refusal_reason") or "refused", 402)
            return "payment_failed"
        # Aucun paiement : la Saga s'est arrêtée avant l'étape 4 (ou le Paiement ne répondait pas)
        await self._compensate(oid, reservation_id, "payment_missing", 503,
                               error=_error("DEPENDENCY_UNAVAILABLE", "Paiement non abouti : commande abandonnée par la réconciliation"))
        return "payment_failed"

    # ---- étapes communes --------------------------------------------------------------------------------------

    async def _reserve(self, oid: UUID, lines: list[dict]):
        return await self.inventory.request("POST", "/v1/reservations", idempotent=True,
                                            headers={"Idempotency-Key": f"resa-{oid}"},
                                            json={"order_id": str(oid), "lines": [{"product_id": ln["product_id"], "quantity": ln["quantity"]} for ln in lines]})

    async def _priced_lines(self, req: CreateOrderRequest) -> list[dict]:
        ids = sorted({ln.product_id for ln in req.lines})
        r = await self.catalog.request("POST", "/v1/catalog/graphql", idempotent=True,
                                       json={"query": PRODUCTS_QUERY, "variables": {"ids": ids}})
        products = {p["productId"]: p for p in (r.json()["data"]["productsByIds"] or []) if p}
        out = []
        for ln in req.lines:
            p = products.get(ln.product_id)
            if not p or p["status"] != "ACTIVE":   # lien product_id vérifié par le code (pas de FK entre services)
                raise ApiError(409, "PRODUCT_UNAVAILABLE", f"Produit {ln.product_id} inconnu ou archivé")
            out.append({"product_id": ln.product_id, "product_name": p["name"],
                        "unit_price_cents": p["currentPrice"]["cents"], "quantity": ln.quantity})
        return out

    async def _compensate(self, oid: UUID, reservation_id: UUID, reason: str, code: int, **kw) -> dict | None:
        # Compensation idempotente. Si le Stock ne répond pas, la réservation expire (TTL) et le Stock la libère seul.
        try:
            await self.inventory.request("POST", f"/v1/reservations/{reservation_id}/release", idempotent=True)
        except ApiError:
            log(logger, logging.ERROR, "compensation_deferred", order_id=str(oid), reservation_id=str(reservation_id))
        return await self._finish(oid, "payment_failed", reason, "order_payment_failed", code, reservation_id=reservation_id, **kw)

    async def _finish(self, oid, status, reason, event, code, *, error: dict | None = None, **ids) -> dict | None:
        """Finalisation depuis pending uniquement : une Saga lente et la réconciliation ne finalisent jamais deux fois."""
        async with self.pool.acquire() as conn:
            body = await repo.transition(conn, oid, status, reason, event_type=event, response_code=code, error=error,
                                         only_from=("pending",), **ids)
        log(logger, logging.INFO, "saga_step", order_id=str(oid), status=status, reason=reason, applied=body is not None)
        return body

    async def _replay(self, idem_key: str, request_hash: str) -> SagaResult | None:
        async with self.pool.acquire() as conn:
            seen = await repo.find_by_idempotency_key(conn, idem_key)
        if not seen:
            return None
        if seen["request_hash"] != request_hash:
            raise ApiError(422, "IDEMPOTENCY_KEY_REUSED", "Clé déjà utilisée pour une autre requête")
        if seen["response_body"] is None:
            _raise_in_progress()
        body = seen["response_body"]
        return SagaResult(seen["order_id"], seen["response_code"], json_loads(body), replayed=True)

    async def _result(self, oid, idem_key, request_hash, code, body) -> SagaResult:
        if body is None:   # finalisée entre-temps par la réconciliation : renvoyer la réponse figée
            return await self._replay(idem_key, request_hash) or _raise_in_progress()
        return SagaResult(oid, code, body)


def _raise_in_progress():
    raise ApiError(409, "IDEMPOTENCY_IN_PROGRESS", "Une requête avec cette Idempotency-Key est en cours de traitement, réessayer plus tard",
                   headers={"Retry-After": "2"})


def _unexpected(target: str, status_code: int) -> ApiError:
    """4xx autre que ceux prévus par la Saga (403 de scope, 404, 422 de validation...) : erreur propre, jamais une 500."""
    return ApiError(502, "UNEXPECTED_RESPONSE", f"Réponse inattendue {status_code} de {target} : commande abandonnée, rien n'a été débité")


def _expect(resp, *codes):
    """Réponse inattendue (403 de scope, 404...) : on n'en tire aucune conclusion, nouvel essai au passage suivant."""
    if resp.status_code not in codes:
        raise ApiError(502, "UNEXPECTED_RESPONSE", f"Réponse inattendue {resp.status_code} (attendu : {codes})")
    return resp


def json_loads(v):
    """asyncpg renvoie jsonb sous forme de texte (aucun codec enregistré)."""
    return json.loads(v) if isinstance(v, str) else v
