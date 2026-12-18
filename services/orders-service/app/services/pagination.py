"""Curseur opaque de GET /v1/orders (pagination par clé created_at + order_id).

Entrées : position de la dernière ligne lue, ou le curseur reçu dans la requête.
Sorties : chaîne base64 URL sans « = » ; couple (created_at, order_id) ; ApiError 422 INVALID_CURSOR si illisible.
"""
import base64
from datetime import datetime
from uuid import UUID

from watchstore_common.errors import ApiError


def encode_cursor(created_at: datetime, order_id: UUID) -> str:
    """Curseur opaque = position de la dernière ligne lue (created_at, order_id), en base64 URL."""
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{order_id}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        created_at, order_id = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode().split("|")
        return datetime.fromisoformat(created_at), UUID(order_id)
    except (ValueError, UnicodeDecodeError):
        raise ApiError(422, "INVALID_CURSOR", "Curseur de pagination illisible : reprendre sans cursor") from None
