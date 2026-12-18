"""Client HTTP d'Ollama : modèles présents, téléchargement, embeddings et génération en flux.

Entrées : OLLAMA_URL, noms des modèles. Routes Ollama : GET /api/tags, POST /api/pull, POST /api/embed,
POST /api/chat (stream NDJSON : une ligne JSON par morceau, « done » sur la dernière).
nomic-embed-text attend un préfixe de tâche (search_document / search_query) : ajouté ici quand le modèle est un nomic.
"""
import json
from collections.abc import AsyncIterator

import httpx


class Ollama:
    def __init__(self, base_url: str, chat_model: str, embed_model: str, *, num_ctx: int, temperature: float,
                 keep_alive: str, max_tokens: int = 120):
        self.http = httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(10.0, read=300.0))
        self.chat_model, self.embed_model = chat_model, embed_model
        self.options = {"num_ctx": num_ctx, "temperature": temperature, "num_predict": max_tokens}
        self.keep_alive = keep_alive

    async def close(self) -> None:
        await self.http.aclose()

    async def models(self) -> set[str]:
        r = await self.http.get("/api/tags")
        r.raise_for_status()
        names = {m["name"] for m in r.json().get("models", [])}
        return names | {n.removesuffix(":latest") for n in names}

    async def pull(self, model: str) -> None:
        r = await self.http.post("/api/pull", json={"model": model, "stream": False}, timeout=httpx.Timeout(10.0, read=3600.0))
        r.raise_for_status()

    def _prefix(self, kind: str) -> str:
        return f"search_{kind}: " if "nomic" in self.embed_model else ""

    async def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        p = self._prefix(kind)
        r = await self.http.post("/api/embed", json={"model": self.embed_model, "input": [p + t for t in texts],
                                                     "keep_alive": self.keep_alive})
        r.raise_for_status()
        return r.json()["embeddings"]

    async def warm_up(self, with_chat: bool = True) -> None:
        """Charge les deux modèles en mémoire (sinon la première question paie leur chargement, plusieurs secondes)."""
        await self.embed(["préchauffage"], kind="query")
        if not with_chat:
            return
        await self.http.post("/api/chat", json={"model": self.chat_model, "messages": [{"role": "user", "content": "ok"}],
                                                "stream": False, "keep_alive": self.keep_alive,
                                                "options": self.options | {"num_predict": 1}})

    async def chat(self, messages: list[dict]) -> AsyncIterator[str]:
        body = {"model": self.chat_model, "messages": messages, "stream": True, "options": self.options,
                "keep_alive": self.keep_alive}
        async with self.http.stream("POST", "/api/chat", json=body) as r:
            r.raise_for_status()
            async for line in r.aiter_lines():
                if not line:
                    continue
                part = json.loads(line)
                if part.get("error"):
                    raise RuntimeError(part["error"])
                if chunk := part.get("message", {}).get("content"):
                    yield chunk
                if part.get("done"):
                    return
