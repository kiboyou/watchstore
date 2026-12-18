"""Logs JSON au format contracts/logs/ sur la sortie standard (collectés par Fluent Bit puis Loki).

Entrées : SERVICE_NAME, LOG_LEVEL. Sortie : configure le logger racine et renvoie le logger du service.
Volontairement autonome (n'importe pas watchstore_common) : pour le vrai code, passer à
watchstore_common.app_factory.create_app, comme les autres services.
"""
import json
import logging
import os
import sys
from datetime import UTC, datetime

SERVICE = os.getenv("SERVICE_NAME", "__NAME__")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({"ts": datetime.now(UTC).isoformat(), "level": record.levelname.lower(), "service": SERVICE,
                           "language": "python", "category": "app", "msg": record.getMessage()}, ensure_ascii=False)


def setup_logging() -> logging.Logger:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), handlers=[handler], force=True)
    return logging.getLogger(SERVICE)
