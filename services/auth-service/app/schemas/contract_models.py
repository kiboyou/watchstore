# Généré depuis contracts/openapi/auth.v1.yaml par 'make gen'. Ne pas modifier à la main.

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field


class Role(StrEnum):
    admin = 'admin'
    catalog_manager = 'catalog_manager'
    analyst = 'analyst'
    logistics = 'logistics'
    courier = 'courier'
    service_account = 'service_account'


class TokenPair(BaseModel):
    access_token: str | None = None
    token_type: Annotated[str | None, Field(examples=['Bearer'])] = None
    expires_in: Annotated[int | None, Field(examples=[900])] = None
    refresh_token: str | None = None
