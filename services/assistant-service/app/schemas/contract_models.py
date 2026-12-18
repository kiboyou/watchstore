# Généré depuis contracts/openapi/assistant.v1.yaml par 'make gen'. Ne pas modifier à la main.

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field


class Kind(StrEnum):
    faq = 'faq'
    product = 'product'


class Source(BaseModel):
    n: int
    title: str
    url: Annotated[
        str | None,
        Field(
            description='null pour une section de FAQ sans page',
            examples=['/montre/WS-000001'],
        ),
    ]
    kind: Kind


class Category(StrEnum):
    AUTOMATIQUE = 'AUTOMATIQUE'
    QUARTZ = 'QUARTZ'
    CONNECTEE = 'CONNECTEE'
    BRACELET = 'BRACELET'


class Image(BaseModel):
    role: str | None = None
    alt: str | None = None
    url: str | None = None


class Price(BaseModel):
    cents: int | None = None
    currency: str | None = None


class CurrentPrice(BaseModel):
    cents: int | None = None
    currency: str | None = None


class ProductCard(BaseModel):
    productId: str
    name: str
    brand: str
    category: Category
    images: list[Image] | None = None
    price: Price
    currentPrice: CurrentPrice
    available: Annotated[
        int | None, Field(description='Stock disponible (Inventory)')
    ] = None
    url: Annotated[str, Field(examples=['/montre/WS-000001'])]


class Error(BaseModel):
    code: str
    message: str
    trace_id: str | None = None
