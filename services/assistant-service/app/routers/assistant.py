"""Routes de l'assistant, servies sous /api/assistant par le Nginx de storefront (même origine que la boutique).

GET  /api/assistant/status : {ready, phase, chunks, model} ; le widget ne s'affiche que si ready.
POST /api/assistant/chat   : corps ChatRequest ; réponse text/event-stream :
       event: sources  data: [{n, title, url, kind}]   (passages numérotés ; url null pour une section sans lien)
       event: products data: [{productId, name, brand, category, images, price, currentPrice, available, url}]
                                                        (fiches affichées sous la réponse, si la question porte sur des montres)
       event: token    data: {"t": "..."}               (morceaux de réponse, dans l'ordre)
       event: done     data: {}
       event: error    data: {"message": "..."}         (panne pendant la génération)
     Erreurs avant le flux : JSON {code, message} (422, 429 RATE_LIMITED, 503 ASSISTANT_STARTING).
Cookie ws_session (facultatif) : relayé à shop pour les commandes du client connecté.
"""
import json
import logging

from fastapi import APIRouter, Cookie, Request
from fastapi.responses import StreamingResponse
from watchstore_common.logs import log

from ..core.config import settings
from ..schemas.chat import ChatRequest
from ..security.rate_limit import client_ip, limit
from ..services import chat_service, intents

router = APIRouter()
logger = logging.getLogger("assistant")


def sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.get("/api/assistant/status")
async def status(request: Request):
    s = request.app.state
    return {"ready": s.ready, "phase": s.phase, "chunks": s.chunks, "model": settings.chat_model}


@router.post("/api/assistant/chat")
async def chat(body: ChatRequest, request: Request, ws_session: str | None = Cookie(None)):
    limit(request)
    history = [t.model_dump() for t in body.history]
    state = request.app.state
    if canned := intents.smalltalk(body.question):
        ans = chat_service.Answer(text=canned)
    else:
        ans = await chat_service.prepare(state, body.question.strip(), history, ws_session, client_ip(request))

    async def events():
        yield sse("sources", ans.sources)
        if ans.cards:
            yield sse("products", ans.cards)
        if ans.text is not None:          # réponse directe : aucun appel au modèle
            yield sse("token", {"t": ans.text})
            yield sse("done", {})
            return
        try:
            async for t in chat_service.generate(state, ans.messages):
                yield sse("token", {"t": t})
            yield sse("done", {})
        except chat_service.BusyError:
            yield sse("error", {"message": "L'assistant est très sollicité, réessayez dans un instant."})
        except Exception as e:
            log(logger, logging.ERROR, "chat_failed", error=str(e)[:300])
            yield sse("error", {"message": "Je n'arrive pas à répondre pour le moment, réessayez dans un instant."})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
