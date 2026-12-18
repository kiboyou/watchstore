"""Assistant de la boutique : chatbot RAG (Retrieval-Augmented Generation) 100 % local.

- Connaissances : FAQ de la boutique (app/knowledge/*.md : livraison, retours, paiement, garantie...) et catalogue
  (API publique de shop), encodés par Ollama (EMBED_MODEL) et rangés dans PostgreSQL avec pgvector (schéma assistant).
- Données en direct, jamais indexées : stock et prix actuels, commandes du client connecté, suivi par e-mail + référence.
- Génération : Ollama (CHAT_MODEL, petit modèle sur CPU), réponse en flux (Server-Sent Events), sources citées.

Démarrage (lifespan) : pool PostgreSQL, clients Ollama et shop, puis tâche de fond : modèles téléchargés s'ils manquent
(phase « pulling »), indexation (« indexing »), puis prêt (« ready ») ; ré-indexation toutes les REINDEX_INTERVAL_S.
Le service répond dès le début (/healthz, /api/assistant/status) : le widget de la boutique reste caché tant que
ready est faux. Profil Compose « assistant » (make up-assistant) : sans lui, la boutique fonctionne sans le widget.
Routes : routers/assistant.py. Appels sortants : clients/. SQL : repositories/. Règles : services/.
"""
import asyncio
import logging
from contextlib import asynccontextmanager

import asyncpg
from watchstore_common.app_factory import create_app
from watchstore_common.logs import log

from .clients.ollama_client import Ollama
from .clients.shop_client import Shop
from .core.config import settings
from .repositories import chunks_repository
from .routers import assistant
from .services import indexer

app = create_app(settings, title="WatchStore Assistant API")
logger = logging.getLogger("assistant")


async def background(state) -> None:
    while True:
        try:
            if not state.ready:
                state.phase = "pulling"
                await indexer.ensure_models(state.ollama, settings.answer_mode == "llm")
                state.phase = "indexing"
            await indexer.reindex(state)
            await state.ollama.warm_up(settings.answer_mode == "llm")          # modèles chargés avant la première question (et gardés KEEP_ALIVE)
            state.chunks = await chunks_repository.count(state.pool)
            state.ready, state.phase = state.chunks > 0, "ready"
            await asyncio.sleep(settings.reindex_interval_s)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # Ollama ou la base pas encore prêts : on réessaie
            log(logger, logging.WARNING, "assistant_not_ready", phase=state.phase, error=str(e)[:300])
            await asyncio.sleep(10)


@asynccontextmanager
async def lifespan(_):
    s = app.state
    s.ready, s.phase, s.chunks = False, "starting", 0
    s.slots = asyncio.Semaphore(settings.max_concurrent)
    s.pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=4)
    s.ollama = Ollama(settings.ollama_url, settings.chat_model, settings.embed_model, num_ctx=settings.num_ctx,
                      temperature=settings.temperature, keep_alive=settings.keep_alive, max_tokens=settings.max_tokens)
    s.shop = Shop(settings.shop_url)
    task = asyncio.create_task(background(s))
    yield
    task.cancel()
    await s.ollama.close()
    await s.shop.close()
    await s.pool.close()

app.router.lifespan_context = lifespan
app.include_router(assistant.router)
