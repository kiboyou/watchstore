# Généré depuis contracts/openapi/logs.v1.yaml par 'make gen'. Ne pas modifier à la main.

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field


class Level(StrEnum):
    debug = 'debug'
    info = 'info'
    warning = 'warning'
    error = 'error'
    critical = 'critical'


class LogLine(BaseModel):
    ts: AwareDatetime | None = None
    service: str | None = None
    language: str | None = None
    level: str | None = None
    line: Annotated[
        str | None,
        Field(description="ligne JSON d'origine, données sensibles masquées"),
    ] = None


class AuditEvent(BaseModel):
    id: int | None = None
    occurred_at: AwareDatetime | None = None
    service: str | None = None
    language: str | None = None
    action: str | None = None
    user_sub: str | None = None
    http_code: int | None = None
    method: str | None = None
    path: str | None = None
    reason: str | None = None
    trace_id: str | None = None
