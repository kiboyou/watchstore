"""Format d'erreur unique de toutes les API : {code, message, trace_id} (voir contracts/openapi).

ApiError(status, code, message, headers) est levée par le code métier, security.py (401/403) et resilience.py (503) ;
install_error_handlers() (appelée par app_factory.create_app) la transforme en réponse JSON avec le statut HTTP et les
en-têtes donnés (ex. Retry-After). current_trace_id() lit le span OpenTelemetry courant (32 caractères hexadécimaux,
« none » hors requête tracée) : il sert aussi à events.py pour relier un événement Kafka à sa requête d'origine.
"""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry import trace


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        self.status, self.code, self.message, self.headers = status, code, message, headers or {}


def current_trace_id() -> str:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else "none"


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status, headers=exc.headers,
                            content={"code": exc.code, "message": exc.message, "trace_id": current_trace_id()})
