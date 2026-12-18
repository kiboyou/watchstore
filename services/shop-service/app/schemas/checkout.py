"""Corps de POST /api/checkout : coordonnées, lignes du panier et moyen de paiement.

Règles de validation (422 sinon) : checkout_id UUID (une par tentative, générée par le navigateur), 1 à 20 lignes,
product_id au format WS-000000, quantité de 1 à 10, pays sur deux lettres ; la carte n'est jamais transmise en clair
(4 derniers chiffres, empreinte SHA-256 ou identifiant Stripe pm_...) ; adresse de livraison obligatoire (shipping).
"""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


class Line(BaseModel):
    product_id: Annotated[str, Field(pattern=r"^WS-[0-9]{6}$")]
    quantity: Annotated[int, Field(ge=1, le=10)]


class Card(BaseModel):
    method: Literal["card"] = "card"
    card_last4: Annotated[str | None, Field(pattern=r"^[0-9]{4}$")] = None
    card_fingerprint: Annotated[str | None, Field(pattern=r"^[0-9a-f]{64}$")] = None
    stripe_payment_method: Annotated[str | None, Field(pattern=r"^pm_[A-Za-z0-9_]{1,250}$")] = None


class Shipping(BaseModel):
    address: Annotated[str, Field(min_length=3, max_length=200)]
    postal_code: Annotated[str, Field(pattern=r"^[0-9A-Za-z -]{2,12}$")]
    city: Annotated[str, Field(min_length=1, max_length=80)]


class Checkout(BaseModel):
    checkout_id: UUID                                   # une par tentative, générée par le navigateur
    email: EmailStr
    first_name: Annotated[str, Field(min_length=1, max_length=80)]
    last_name: Annotated[str, Field(min_length=1, max_length=80)]
    country_code: Annotated[str, Field(pattern=r"^[A-Z]{2}$")] = "FR"
    phone: Annotated[str | None, Field(max_length=30)] = None
    shipping: Shipping                                  # adresse remise au livreur
    lines: Annotated[list[Line], Field(min_length=1, max_length=20)]
    payment: Card
