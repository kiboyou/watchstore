"""Règle de blocage d'un client à la caisse de la boutique (alertes fraud_* du job Spark fraud_detection).

blocked = au moins une alerte critique de moins de fraud_block_minutes ; blocked_until = la plus récente + ce délai.
Une alerte warning (fraud_abnormal_amount) est renvoyée sans bloquer.
"""
from datetime import timedelta

from ..core.config import settings
from ..repositories import analytics_repository as repo


async def status(pool, customer_id: str) -> dict:
    rows = await repo.fraud_alerts(pool, customer_id, settings.fraud_block_minutes)
    critical = [r for r in rows if r["severity"] == "critical"]
    until = (critical[0]["detected_at"] + timedelta(minutes=settings.fraud_block_minutes)) if critical else None
    return {"customer_id": customer_id, "blocked": bool(critical), "blocked_until": until, "alerts": [dict(r) for r in rows]}
