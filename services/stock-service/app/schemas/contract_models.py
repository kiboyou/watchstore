# Généré depuis contracts/openapi/inventory.v1.yaml par 'make gen'. Ne pas modifier à la main.

from __future__ import annotations

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field


class Kind(StrEnum):
    main = 'main'
    boutique = 'boutique'
    secure_vault = 'secure_vault'


class Status(StrEnum):
    normal = 'normal'
    saturation_proche = 'saturation_proche'


class Warehouse(BaseModel):
    warehouse_id: Annotated[str | None, Field(examples=['WH-REI'])] = None
    name: str | None = None
    city: str | None = None
    kind: Kind | None = None
    capacity_units: int | None = None
    units_on_hand: int | None = None
    fill_pct: float | None = None
    status: Status | None = None


class StockLevel(BaseModel):
    product_id: str | None = None
    warehouse_id: str | None = None
    on_hand: int | None = None
    reserved: int | None = None
    available: int | None = None
    reorder_threshold: int | None = None
    version: int | None = None


class StockReceipt(BaseModel):
    product_id: str
    warehouse_id: str
    quantity_received: Annotated[int, Field(ge=1)]
    on_hand: Annotated[int, Field(ge=0)]
    available: Annotated[int, Field(ge=0)]
    version: Annotated[int, Field(ge=1)]


class StockReceiptRequest(BaseModel):
    warehouse_id: Annotated[str, Field(examples=['WH-REI'], pattern='^WH-[A-Z]{3}$')]
    quantity: Annotated[int, Field(ge=1, le=100000)]


class Status1(StrEnum):
    active = 'active'
    confirmed = 'confirmed'
    released = 'released'
    expired = 'expired'


class ReservationState(BaseModel):
    reservation_id: UUID
    status: Status1


class Reservation(BaseModel):
    reservation_id: UUID | None = None
    order_id: UUID | None = None
    status: Status1 | None = None
    expires_at: AwareDatetime | None = None
