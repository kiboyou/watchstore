"""Routes de commande : POST /api/checkout (commande et paiement) et GET /api/orders/lookup (suivi sans compte).

Entrées : corps Checkout (schemas/checkout.py) ; paramètres email et ref. Les deux routes passent d'abord par la limite
de débit (security/rate_limit.py).
Sorties : JSON de services/checkout_service.py ; statut 201 ou 202 recopié d'Orders.
"""
from fastapi import APIRouter, Request, Response

from ..schemas.checkout import Checkout
from ..security.rate_limit import limit
from ..services import checkout_service

router = APIRouter()


@router.post("/api/checkout", status_code=201)
async def checkout(body: Checkout, request: Request, response: Response):
    limit(request, str(body.email), "checkout")
    return await checkout_service.checkout(request.app.state, body, response)


@router.get("/api/orders/lookup")
async def lookup(email: str, ref: str, request: Request):
    """Suivi d'une commande sans compte : l'e-mail ET la référence doivent correspondre."""
    limit(request, email, "lookup")
    return await checkout_service.lookup(request.app.state, email, ref)
