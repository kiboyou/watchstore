# Généré depuis contracts/openapi/shop.v1.yaml par 'make gen'. Ne pas modifier à la main.

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, EmailStr, Field


class Error(BaseModel):
    code: Annotated[str, Field(examples=['PAYMENT_REFUSED'])]
    message: Annotated[
        str, Field(description='message en français, affichable au client')
    ]
    trace_id: Annotated[
        str,
        Field(
            description="Identifiant OpenTelemetry pour retrouver l'appel dans Jaeger"
        ),
    ]


class PaymentProvider(StrEnum):
    stripe = 'stripe'
    simulation = 'simulation'


class ShopConfig(BaseModel):
    stripe_publishable_key: Annotated[
        str | None,
        Field(
            description='clé publique Stripe de TEST (pk_test_...), null en simulation'
        ),
    ]
    payment_provider: PaymentProvider


class Money(BaseModel):
    cents: int | None = None
    currency: Annotated[str | None, Field(examples=['EUR'])] = None


class Role(StrEnum):
    MAIN = 'MAIN'
    DIAL = 'DIAL'
    SIDE = 'SIDE'
    STRAP = 'STRAP'
    LIFESTYLE = 'LIFESTYLE'


class ProductImage(BaseModel):
    role: Role | None = None
    alt: str | None = None
    url: Annotated[
        str | None, Field(description="URL de l'image en 1 200 px de large")
    ] = None


class Category(StrEnum):
    AUTOMATIQUE = 'AUTOMATIQUE'
    QUARTZ = 'QUARTZ'
    CONNECTEE = 'CONNECTEE'
    BRACELET = 'BRACELET'


class Product(BaseModel):
    productId: Annotated[str, Field(pattern='^WS-[0-9]{6}$')]
    name: str
    brand: str | None = None
    collectionName: str | None = None
    category: Category | None = None
    gender: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    price: Money | None = None
    currentPrice: Money | None = None
    images: list[ProductImage] | None = None
    attributes: Annotated[
        dict[str, Any] | None,
        Field(
            description='Attributs propres au type de montre ; __typename = AutomaticAttributes, QuartzAttributes, SmartAttributes ou StrapAttributes'
        ),
    ] = None


class ProductList(BaseModel):
    items: list[Product]
    total: Annotated[
        int,
        Field(
            description='nombre total de produits correspondants (totalCount du Catalogue)'
        ),
    ]


class Status(StrEnum):
    ACTIVE = 'ACTIVE'


class ProductDetail(Product):
    status: Status | None = None
    available: Annotated[
        int,
        Field(
            description='stock disponible, somme des entrepôts (0 si le Stock ne répond pas en 200)',
            ge=0,
        ),
    ]


class RegisterRequest(BaseModel):
    email: EmailStr
    password: Annotated[str, Field(max_length=200, min_length=10)]
    first_name: Annotated[str, Field(max_length=80, min_length=1)]
    last_name: Annotated[str, Field(max_length=80, min_length=1)]


class LoginRequest(BaseModel):
    email: EmailStr
    password: Annotated[str, Field(max_length=200)]


class Profile(BaseModel):
    email: Annotated[str, Field(description='en minuscules')]
    first_name: str
    last_name: str
    created_at: AwareDatetime


class CheckoutLine(BaseModel):
    product_id: Annotated[str, Field(pattern='^WS-[0-9]{6}$')]
    quantity: Annotated[int, Field(ge=1, le=10)]


class Method(StrEnum):
    card = 'card'


class CardPayment(BaseModel):
    method: Method | None = 'card'
    card_last4: Annotated[str | None, Field(pattern='^[0-9]{4}$')] = None
    card_fingerprint: Annotated[str | None, Field(pattern='^[0-9a-f]{64}$')] = None
    stripe_payment_method: Annotated[
        str | None, Field(pattern='^pm_[A-Za-z0-9_]{1,250}$')
    ] = None


class Shipping(BaseModel):
    address: Annotated[str, Field(max_length=200, min_length=3)]
    postal_code: Annotated[str, Field(pattern='^[0-9A-Za-z -]{2,12}$')]
    city: Annotated[str, Field(max_length=80, min_length=1)]


class CheckoutRequest(BaseModel):
    checkout_id: Annotated[
        UUID,
        Field(
            description="une valeur par tentative de paiement, générée par le navigateur (clé d'idempotence)"
        ),
    ]
    email: EmailStr
    first_name: Annotated[str, Field(max_length=80, min_length=1)]
    last_name: Annotated[str, Field(max_length=80, min_length=1)]
    country_code: Annotated[str | None, Field(pattern='^[A-Z]{2}$')] = 'FR'
    phone: Annotated[str | None, Field(max_length=30)] = None
    shipping: Annotated[
        Shipping, Field(description='Adresse de livraison, remise au livreur')
    ]
    lines: Annotated[list[CheckoutLine], Field(max_length=20, min_length=1)]
    payment: CardPayment


class CheckoutResult(BaseModel):
    order_id: UUID
    order_ref: Annotated[str, Field(examples=['WS-2026-000123'])]
    status: Annotated[str, Field(examples=['paid'])]
    total_cents: int


class OrderSummary(BaseModel):
    order_id: UUID
    order_ref: Annotated[str, Field(examples=['WS-2026-000123'])]
    status: Annotated[str, Field(examples=['paid'])]
    total_cents: int
    currency: Annotated[str, Field(examples=['EUR'])]
    created_at: AwareDatetime


class Status1(StrEnum):
    assigned = 'assigned'
    delivered = 'delivered'
    failed = 'failed'
    locked = 'locked'


class Delivery(BaseModel):
    status: Status1 | None = None
    courier_name: str | None = None
    code: Annotated[str | None, Field(pattern='^[0-9]{4}$')] = None
    assigned_at: AwareDatetime | None = None
    closed_at: AwareDatetime | None = None


class OrderTracking(BaseModel):
    order_ref: str | None = None
    status: str | None = None
    total_cents: int | None = None
    currency: str | None = None
    created_at: AwareDatetime | None = None
    lines: list[dict[str, Any]] | None = None
    history: list[dict[str, Any]] | None = None
    ship_address: str | None = None
    ship_postal_code: str | None = None
    ship_city: str | None = None
    delivery: Annotated[
        Delivery | None,
        Field(
            description="Dernière livraison ; code (4 chiffres) à donner au livreur, seulement tant qu'elle est en cours"
        ),
    ] = None
