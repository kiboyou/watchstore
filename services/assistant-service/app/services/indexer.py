"""Indexation de la base de connaissances dans pgvector : FAQ (app/knowledge/*.md) et catalogue (API shop).

- FAQ : un passage par section « ## » de chaque fichier Markdown (titre = section, lien = champ « lien: » facultatif).
- Catalogue : un passage par montre active (marque, nom, catégorie, prix, promotion, description coupée à 240
  caractères, caractéristiques), lien /montre/<id> ; la liste est aussi gardée en mémoire (state.catalog) pour le
  filtre par budget de chat_service.py. Le STOCK n'est pas indexé : il change à chaque vente, il est lu en direct au moment de répondre.
- Seuls les passages dont le texte (ou le modèle d'embeddings) a changé sont ré-encodés ; ceux qui ont disparu
  (montre retirée, section supprimée) sont effacés.
Lancé au démarrage puis toutes les REINDEX_INTERVAL_S secondes (main.py) ; télécharge d'abord les modèles absents.
"""
import hashlib
import logging
import re
from pathlib import Path

from watchstore_common.logs import log

from ..repositories import chunks_repository as repo

logger = logging.getLogger("assistant")
KNOWLEDGE = Path(__file__).resolve().parent.parent / "knowledge"
CATEGORY = {"AUTOMATIQUE": "montre automatique", "QUARTZ": "montre à quartz", "CONNECTEE": "montre connectée",
            "BRACELET": "bracelet de montre"}
ATTR = {"calibre": "calibre", "reserveMarcheH": "réserve de marche (h)", "etancheiteM": "étanchéité (m)",
        "diametreMm": "diamètre du boîtier (mm)", "materiauBoitier": "boîtier", "verre": "verre", "typePile": "pile",
        "bracelet": "bracelet", "autonomieJours": "autonomie (jours)", "os": "système", "capteurs": "capteurs",
        "compatibilite": "compatibilité", "etancheiteAtm": "étanchéité (ATM)", "ecran": "écran",
        "largeurMm": "largeur (mm)", "matiere": "matière", "boucle": "boucle", "couleur": "couleur"}


def euros(cents: int) -> str:
    return f"{cents / 100:,.2f} €".replace(",", " ").replace(".", ",")


def faq_chunks(folder: Path = KNOWLEDGE) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.md")):
        for block in re.split(r"(?m)^## ", f.read_text(encoding="utf-8"))[1:]:
            title, _, body = block.partition("\n")
            url = None
            if m := re.search(r"(?m)^lien:\s*(\S+)\s*$", body):
                url, body = m.group(1), body.replace(m.group(0), "")
            body = body.strip()
            if body:
                slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
                out.append({"id": f"faq:{f.stem}#{slug}", "kind": "faq", "title": title.strip(), "url": url,
                            "content": f"{title.strip()}\n{body}"})
    return out


def product_chunk(p: dict) -> dict:
    price, current = p["price"]["cents"], p["currentPrice"]["cents"]
    lines = [f"{p['brand']} {p['name']} ({CATEGORY.get(p['category'], p['category'].lower())}"
             + (f", collection {p['collectionName']}" if p.get("collectionName") else "")
             + (f", {p['gender'].lower()}" if p.get("gender") else "") + ")",
             f"Prix : {euros(current)}" + (f" au lieu de {euros(price)} (promotion)" if current < price else ""),
             f"Référence produit : {p['productId']}"]
    if p.get("description"):
        d = p["description"]
        lines.append(d if len(d) <= 240 else d[:240].rsplit(" ", 1)[0] + "…")
    attrs = [f"{ATTR.get(k, k)} : {v}" for k, v in (p.get("attributes") or {}).items()
             if k != "__typename" and v not in (None, "", [])]
    if attrs:
        lines.append("Caractéristiques : " + " ; ".join(str(a) for a in attrs))
    if p.get("tags"):
        lines.append("Mots-clés : " + ", ".join(p["tags"]))
    return {"id": f"product:{p['productId']}", "kind": "product", "title": f"{p['brand']} {p['name']}",
            "url": f"/montre/{p['productId']}", "ref": p["productId"], "content": "\n".join(lines)}


async def ensure_models(ollama, with_chat: bool = True) -> None:
    """Télécharge les modèles absents ; le modèle de rédaction seulement en mode llm (inutile en mode rapide)."""
    present = await ollama.models()
    for model in (ollama.embed_model, *([ollama.chat_model] if with_chat else [])):
        if model not in present:
            log(logger, logging.INFO, "model_pull_started", model=model)
            await ollama.pull(model)
            log(logger, logging.INFO, "model_pull_done", model=model)


async def reindex(state) -> dict:
    chunks = faq_chunks()
    try:
        state.catalog = await state.shop.products()
        chunks += [product_chunk(p) for p in state.catalog]
        catalog_ok = True
    except Exception as e:  # catalogue indisponible : on garde les fiches déjà indexées
        log(logger, logging.WARNING, "catalog_unavailable", error=str(e)[:200])
        catalog_ok = False
    known = await repo.hashes(state.pool)
    for c in chunks:
        c["hash"] = hashlib.sha256(f"{state.ollama.embed_model}\n{c['content']}".encode()).hexdigest()
    todo = [c for c in chunks if known.get(c["id"]) != c["hash"]]
    for i in range(0, len(todo), 16):
        batch = todo[i:i + 16]
        for c, e in zip(batch, await state.ollama.embed([c["content"] for c in batch]), strict=True):
            c["embedding"] = e
        await repo.upsert(state.pool, batch)
    removed = await repo.delete_except(state.pool, "faq", [c["id"] for c in chunks if c["kind"] == "faq"])
    if catalog_ok:
        removed += await repo.delete_except(state.pool, "product", [c["id"] for c in chunks if c["kind"] == "product"])
    stats = {"chunks": len(chunks), "embedded": len(todo), "removed": removed}
    log(logger, logging.INFO, "reindex_done", **stats)
    return stats
