"""Logs JSON sur la sortie standard, au format commun contracts/logs/log_record.schema.json.

Le collecteur Fluent Bit les envoie dans Loki (recherche) et, pour category="audit", dans le topic
watchstore.audit.v1 que le service Logs range dans le journal d'audit infalsifiable (ADR-020).

Une ligne = {ts, level, service, language="python", category (app par défaut), msg, logger, trace_id, span_id} + champs
libres passés à log(logger, niveau, "nom_stable", category="audit", user_sub=..., ...). setup_logging() remplace les
handlers du logger racine (appelée par app_factory.create_app) et fait taire uvicorn.access (déjà tracé par Traefik/OTel).
Équivalent PHP : libs/php/watchstore-common/src/JsonLogFormatter.php.
"""
import json
import logging
import sys
from datetime import UTC, datetime

from opentelemetry import trace

LEVELS = {"WARNING": "warning", "ERROR": "error", "CRITICAL": "critical", "INFO": "info", "DEBUG": "debug"}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        ctx = trace.get_current_span().get_span_context()
        fields = dict(getattr(record, "extra_fields", {}))
        doc = {
            "ts": datetime.now(UTC).isoformat(),
            "level": LEVELS.get(record.levelname, "info"),
            "service": self.service,
            "language": "python",
            "category": fields.pop("category", "app"),
            "msg": record.getMessage(),
            "logger": record.name,
            "trace_id": format(ctx.trace_id, "032x") if ctx.is_valid else None,
            "span_id": format(ctx.span_id, "016x") if ctx.is_valid else None,
        }
        doc.update(fields)
        if record.exc_info:
            doc["exception"] = self.formatException(record.exc_info)
        return json.dumps(doc, ensure_ascii=False, default=str)


def setup_logging(service: str, level: str = "INFO") -> logging.Logger:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for noisy in ("uvicorn.access",):        # l'accès HTTP est déjà tracé par Traefik et OpenTelemetry
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return logging.getLogger(service)


def log(logger: logging.Logger, level: int, msg: str, **fields) -> None:
    """msg = nom stable de l'événement ; category="audit" pour ce qui doit entrer au journal d'audit."""
    logger.log(level, msg, extra={"extra_fields": fields})
