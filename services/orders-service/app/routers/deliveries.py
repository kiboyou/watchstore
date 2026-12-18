"""Endpoints /v1/couriers et /v1/deliveries (livreurs et livraisons). Aucune logique métier : services/delivery_service.py.

Rôles : admin, logistics (livreurs, attribution) ; analyst en lecture ; courier pour ses livraisons (mine, confirm, fail).
"""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from watchstore_common.security import Principal, require_role

from ..repositories import delivery_repository
from ..services import delivery_service

router = APIRouter()


class NewCourier(BaseModel):
    courier_id: UUID
    name: Annotated[str, Field(min_length=1, max_length=80)]
    phone: Annotated[str | None, Field(max_length=30)] = None
    zone: Annotated[str | None, Field(max_length=80)] = None


class Assign(BaseModel):
    order_id: UUID
    courier_id: UUID


class Confirm(BaseModel):
    code: Annotated[str, Field(pattern=r"^[0-9]{4}$")]
    recipient_name: Annotated[str | None, Field(max_length=80)] = None
    note: Annotated[str | None, Field(max_length=300)] = None


class Fail(BaseModel):
    reason: Annotated[str, Field(min_length=3, max_length=300)]


class Active(BaseModel):
    active: bool


@router.get("/v1/couriers", dependencies=[require_role("admin", "logistics")])
async def couriers(request: Request, active: bool | None = None):
    return await delivery_repository.list_couriers(request.app.state.pool, active)


@router.post("/v1/couriers", status_code=201)
async def create_courier(body: NewCourier, request: Request, p: Principal = require_role("admin", "logistics")):
    return await delivery_service.create_courier(request.app.state.pool, body.model_dump(), p)


@router.patch("/v1/couriers/{courier_id}")
async def set_active(courier_id: UUID, body: Active, request: Request, p: Principal = require_role("admin", "logistics")):
    return await delivery_service.set_active(request.app.state.pool, courier_id, body.active, p)


@router.get("/v1/deliveries", dependencies=[require_role("admin", "analyst", "logistics")])
async def deliveries(request: Request, status: str | None = None, limit: int = Query(100, ge=1, le=200)):
    return await delivery_repository.list_deliveries(request.app.state.pool, status, limit)


@router.post("/v1/deliveries", status_code=201)
async def assign(body: Assign, request: Request, p: Principal = require_role("admin", "logistics")):
    return await delivery_service.assign(request.app.state.pool, body.order_id, body.courier_id, p)


@router.get("/v1/deliveries/mine")
async def mine(request: Request, p: Principal = require_role("courier")):
    return await delivery_repository.courier_deliveries(request.app.state.pool, UUID(p.sub))


@router.post("/v1/deliveries/{delivery_id}/confirm")
async def confirm(delivery_id: UUID, body: Confirm, request: Request, p: Principal = require_role("courier")):
    return await delivery_service.confirm(request.app.state.pool, delivery_id, body.model_dump(), p)


@router.post("/v1/deliveries/{delivery_id}/fail")
async def fail(delivery_id: UUID, body: Fail, request: Request, p: Principal = require_role("courier")):
    return await delivery_service.fail(request.app.state.pool, delivery_id, body.reason, p)
