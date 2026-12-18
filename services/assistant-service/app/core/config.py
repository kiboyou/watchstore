"""Configuration de l'assistant, lue dans les variables d'environnement (services/assistant-service/compose.yaml).

Hérite de BaseServiceSettings (SERVICE_NAME, DATABASE_URL du rôle svc_assistant, OTLP_ENDPOINT, JWT_PUBLIC_KEY_PATH,
LOG_LEVEL). Ajoute : SHOP_URL (API publique de la boutique, lue comme le navigateur), OLLAMA_URL, CHAT_MODEL et
EMBED_MODEL (téléchargés au premier démarrage), REINDEX_INTERVAL_S (catalogue relu, seuls les textes modifiés sont
ré-encodés), TOP_K (passages donnés au modèle), NUM_CTX (fenêtre du modèle : 1024 suffit au prompt court), MAX_TOKENS (longueur maximale d'une réponse),
KEEP_ALIVE (modèles gardés chargés : pas de rechargement entre deux questions),
CHAT_PER_IP_PER_5MIN (limite de débit), MAX_CONCURRENT (générations simultanées : 1 sur CPU).
"""
from watchstore_common.app_factory import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "assistant"
    shop_url: str = "http://shop:8000"
    ollama_url: str = "http://ollama:11434"
    answer_mode: str = "extract"         # extract : < 1 s, sans modèle ; llm : rédigé par Ollama (lent sur CPU)
    chat_model: str = "qwen2.5:1.5b"
    embed_model: str = "nomic-embed-text"
    reindex_interval_s: int = 600
    top_k: int = 3
    num_ctx: int = 1024
    max_tokens: int = 120
    temperature: float = 0.2
    keep_alive: str = "4h"
    chat_per_ip_per_5min: int = 20
    max_concurrent: int = 1
    queue_timeout_s: float = 45.0


settings = Settings()
