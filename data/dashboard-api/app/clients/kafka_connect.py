"""Client de l'API REST de Kafka Connect (profil stream) : connecteurs Debezium et état de leurs tâches."""
import httpx

from ..core.config import settings


async def connectors(c: httpx.AsyncClient) -> dict:
    return (await c.get(f"{settings.kafka_connect_url}/connectors", params={"expand": "status"})).json()
