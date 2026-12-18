# Généré depuis contracts/openapi/orders.v1.yaml par 'make gen'. Ne pas modifier à la main.

from __future__ import annotations

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field


class OrderStatus(StrEnum):
    pending = 'pending'
    paid = 'paid'
    preparing = 'preparing'
    shipped = 'shipped'
    delivered = 'delivered'
    payment_failed = 'payment_failed'
    cancelled = 'cancelled'


class Shipping(BaseModel):
    address: Annotated[str, Field(max_length=200, min_length=3)]
    postal_code: Annotated[str, Field(max_length=12, min_length=2)]
    city: Annotated[str, Field(max_length=80, min_length=1)]


class Line(BaseModel):
    product_id: Annotated[str, Field(pattern='^WS-[0-9]{6}$')]
    quantity: Annotated[int, Field(ge=1, le=10)]


class Method(StrEnum):
    card = 'card'
    paypal = 'paypal'
    transfer = 'transfer'


class Payment(BaseModel):
    method: Method
    card_last4: Annotated[str | None, Field(pattern='^[0-9]{4}$')] = None
    card_fingerprint: Annotated[
        str | None,
        Field(
            description='Empreinte SHA-256 de la carte (calculée par la boutique), transmise au Paiement pour la détection de fraude',
            pattern='^[0-9a-f]{64}$',
        ),
    ] = None
    stripe_payment_method: Annotated[
        str | None,
        Field(
            description='Payment method Stripe (mode test) créé par la boutique ; sans lui, paiement simulé',
            pattern='^pm_[A-Za-z0-9_]{1,250}$',
        ),
    ] = None


class CreateOrderRequest(BaseModel):
    customer_id: UUID
    shipping: Annotated[
        Shipping | None,
        Field(
            description='Adresse de livraison (boutique) ; le pays est celui du client'
        ),
    ] = None
    lines: Annotated[list[Line], Field(max_length=20, min_length=1)]
    payment: Payment


class ToStatus(StrEnum):
    preparing = 'preparing'
    shipped = 'shipped'
    delivered = 'delivered'
    cancelled = 'cancelled'


class StatusChangeRequest(BaseModel):
    to_status: ToStatus
    reason: Annotated[
        str | None,
        Field(description='Motif libre, obligatoire pour cancelled', max_length=500),
    ] = None


class Customer(BaseModel):
    customer_id: UUID
    email: Annotated[str, Field(description='En minuscules')]
    first_name: str | None = None
    last_name: str | None = None
    country_code: Annotated[str | None, Field(max_length=2, min_length=2)] = None
    created_at: AwareDatetime | None = None


class OrderLine(BaseModel):
    product_id: str | None = None
    product_name: str | None = None
    unit_price_cents: int | None = None
    quantity: int | None = None
    line_total_cents: int | None = None


class StatusChange(BaseModel):
    from_status: str | None = None
    to_status: str | None = None
    reason: str | None = None
    changed_at: AwareDatetime | None = None


class OrderSummary(BaseModel):
    order_id: UUID
    order_ref: Annotated[str, Field(examples=['WS-2026-000123'])]
    customer_name: str | None = None
    status: OrderStatus
    total_cents: int
    currency: Annotated[str | None, Field(examples=['EUR'])] = None
    created_at: AwareDatetime


class DeliveryStatus(StrEnum):
    assigned = 'assigned'
    delivered = 'delivered'
    failed = 'failed'
    locked = 'locked'


class Courier(BaseModel):
    courier_id: UUID
    name: str
    phone: str | None = None
    zone: str | None = None
    active: bool
    open_deliveries: Annotated[int | None, Field(description='Livraisons en cours')] = (
        None
    )
    delivered_today: int | None = None


class Delivery(BaseModel):
    delivery_id: UUID
    order_id: UUID
    order_ref: str
    courier_id: UUID
    courier_name: str | None = None
    status: DeliveryStatus
    attempts: int | None = None
    assigned_at: AwareDatetime
    closed_at: AwareDatetime | None = None
    recipient_name: str | None = None
    note: str | None = None
    customer_name: str | None = None
    customer_phone: str | None = None
    ship_address: str | None = None
    ship_postal_code: str | None = None
    ship_city: str | None = None
    country_code: str | None = None
    items: Annotated[int | None, Field(description="Nombre d'articles")] = None
    code: Annotated[
        str | None, Field(description='Seulement pour la boutique (compte technique)')
    ] = None


class Error(BaseModel):
    code: Annotated[str, Field(examples=['INSUFFICIENT_STOCK'])]
    message: str
    trace_id: Annotated[
        str,
        Field(
            description="Identifiant OpenTelemetry pour retrouver l'appel dans Jaeger"
        ),
    ]


class Order(OrderSummary):
    lines: list[OrderLine] | None = None
    history: list[StatusChange] | None = None
    reservation_id: UUID | None = None
    payment_id: UUID | None = None
    ship_address: str | None = None
    ship_postal_code: str | None = None
    ship_city: str | None = None
    delivery: Annotated[
        Delivery | None,
        Field(
            description='Dernière livraison de la commande ; code renseigné seulement pour un compte technique (boutique)'
        ),
    ] = None
