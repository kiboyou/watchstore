# Généré depuis contracts/openapi/payments.v1.yaml par 'make gen'. Ne pas modifier à la main.

from __future__ import annotations

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field


class Error(BaseModel):
    code: Annotated[str, Field(examples=['NOT_FOUND'])]
    message: str
    trace_id: str


class Method(StrEnum):
    card = 'card'
    paypal = 'paypal'
    transfer = 'transfer'


class ChargeRequest(BaseModel):
    order_id: UUID
    amount_cents: Annotated[int, Field(ge=1)]
    currency: str | None = 'EUR'
    method: Method
    card_last4: Annotated[str | None, Field(pattern='^[0-9]{4}$')] = None
    customer_id: Annotated[
        UUID | None, Field(description='Client payeur (règles de fraude par client)')
    ] = None
    card_fingerprint: Annotated[
        str | None,
        Field(
            description="Empreinte SHA-256 de la carte ; remplacée par l'empreinte Stripe quand Stripe en fournit une",
            pattern='^[0-9a-f]{64}$',
        ),
    ] = None
    stripe_payment_method: Annotated[
        str | None,
        Field(
            description='Payment method Stripe (mode test) ; utilisé seulement si STRIPE_SECRET_KEY est défini',
            pattern='^pm_[A-Za-z0-9_]{1,250}$',
        ),
    ] = None


class Status(StrEnum):
    authorized = 'authorized'
    captured = 'captured'
    refused = 'refused'
    refunded = 'refunded'


class Provider(StrEnum):
    simulation = 'simulation'
    stripe = 'stripe'


class Payment(BaseModel):
    payment_id: UUID | None = None
    order_id: UUID | None = None
    amount_cents: int | None = None
    currency: Annotated[str | None, Field(examples=['EUR'])] = None
    method: Method | None = None
    status: Status | None = None
    refusal_reason: Annotated[str | None, Field(examples=['AMOUNT_OVER_LIMIT'])] = None
    provider: Annotated[
        Provider | None, Field(description='Prestataire qui a traité le paiement')
    ] = None
    created_at: AwareDatetime | None = None
