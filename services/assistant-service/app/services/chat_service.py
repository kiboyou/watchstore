"""Réponse de l'assistant, pensée pour répondre en moins de 3 secondes sur un CPU partagé.

Deux chemins :
- RÉPONSE DIRECTE (code, sans modèle, < 1 s) : commandes (client connecté ou e-mail + référence), budget (« moins de
  500 € »), recherche de montres par catégorie, politesses (routeur). Le texte est écrit par le code et les montres
  sont envoyées en fiches visuelles (photo, prix, stock en direct) : aucun chiffre ne peut être inventé.
- RÉPONSE EXTRAITE (mode « rapide », par défaut, ANSWER_MODE=extract) pour les questions ouvertes : les phrases du
  passage trouvé par la recherche qui répondent à la question (services/extract.py), sans modèle : < 1 s.
- RÉPONSE RÉDIGÉE (ANSWER_MODE=llm, Ollama) pour les questions ouvertes (livraison, retours, entretien, une montre précise) : prompt
  COURT (consigne brève, 2 passages coupés à 450 caractères, 2 derniers échanges) : le temps avant le premier mot
  dépend surtout du nombre de tokens à lire (environ 300 au lieu de 900) ; réponse limitée à MAX_TOKENS.
Recherche : embedding de la question puis recherche hybride pgvector + texte intégral (repositories/).
MAX_CONCURRENT générations à la fois (CPU) : au-delà, attente puis événement error après QUEUE_TIMEOUT_S.
"""
import asyncio
import logging
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from watchstore_common.errors import ApiError
from watchstore_common.logs import log

from ..core.config import settings
from ..repositories import chunks_repository as repo
from . import extract, intents
from .indexer import euros

logger = logging.getLogger("assistant")

STATUS = {"pending": "paiement en cours", "paid": "confirmée (payée), en attente de préparation",
          "preparing": "en préparation à l'entrepôt", "shipped": "expédiée, en cours de livraison", "delivered": "livrée",
          "payment_failed": "paiement refusé", "cancelled": "annulée"}

SYSTEM = """Tu es Léa, assistante de la boutique de montres WatchStore. Réponds en français, en 1 à 3 phrases courtes,
UNIQUEMENT d'après le CONTEXTE. N'invente aucun prix, délai ni stock ; si l'information manque, propose le service
client. Si la question est sans rapport avec la boutique, réponds : « Je ne peux répondre qu'aux questions sur nos
montres et vos commandes. »"""
CATEGORY_LABEL = {"AUTOMATIQUE": "automatiques", "QUARTZ": "à quartz", "CONNECTEE": "connectées", "BRACELET": "bracelets"}
# Une question sur une caractéristique précise mérite une phrase rédigée, pas seulement des fiches
SPECIFIC = re.compile(r"comment|pourquoi|que faire|qu'est|c'est quoi|remont|fonctionn|[ée]tanch|garantie|pile|taille|diam[èe]tre|calibre|autonomie|compatib|r[ée]serve|verre|"
                      r"poids|diff[ée]rence|comparer|entretien|r[ée]gl", re.I)


@dataclass
class Answer:
    sources: list[dict] = field(default_factory=list)
    cards: list[dict] = field(default_factory=list)
    text: str | None = None                 # réponse directe (aucun appel au modèle)
    messages: list[dict] | None = None      # sinon : messages pour Ollama


async def fresh_cards(state, products: list[dict]) -> list[dict]:
    """Fiches à jour (stock et prix lus en direct à shop) ; les montres retirées de la vente sont omises."""
    got = await asyncio.gather(*(state.shop.product(p["productId"]) for p in products), return_exceptions=True)
    return [{k: g.get(k) for k in ("productId", "name", "brand", "category", "images", "price", "currentPrice",
                                    "available")} | {"url": f"/montre/{g['productId']}"} for g in got if isinstance(g, dict)]


async def order_data(state, question: str, session: str | None, ip: str) -> str | None:
    """Réponse directe sur les commandes, ou None si la question n'en parle pas."""
    if not intents.about_orders(question):
        return None
    ref, mail = intents.order_ref(question), intents.email(question)
    if ref and mail:
        o = await state.shop.lookup(mail, ref, ip)
        return (f"Votre commande **{ref}** du {o['created_at'][:10]} est **{STATUS.get(o['status'], o['status'])}** "
                f"(total {euros(o['total_cents'])}). Le détail est sur la page « Suivre ma commande »." if o else
                f"Je ne trouve aucune commande {ref} associée à l'e-mail {mail}. Vérifiez la référence indiquée sur "
                "votre confirmation de commande.")
    orders = await state.shop.my_orders(session, ip) if session else None
    if orders is None:
        return ("Pour voir vos commandes, connectez-vous à votre compte (page « Mon compte »). Sans compte, donnez-moi "
                "la référence de la commande (WS-AAAA-NNNNNN) **et** l'e-mail utilisé, ou utilisez la page "
                "« Suivre ma commande ».")
    if not orders:
        return "Je ne vois aucune commande associée à votre compte pour le moment."
    if ref:
        orders = [o for o in orders if o["order_ref"].upper() == ref] or orders
    lines = [f"- **{o['order_ref']}** du {o['created_at'][:10]} : {STATUS.get(o['status'], o['status'])}, "
             f"{euros(o['total_cents'])}" for o in orders[:5]]
    return ("Voici votre commande :" if len(lines) == 1 else "Voici vos dernières commandes :") + "\n" + "\n".join(lines)


def by_catalog(state, question: str) -> tuple[str, list[dict]] | None:
    """Budget, catégorie et/ou marque (sans question précise) : filtre EXACT du catalogue en mémoire, moins chères d'abord.
    Renvoie (texte, montres) ou None si la question n'est pas une recherche de montres."""
    catalog = getattr(state, "catalog", None) or []
    b, cat = intents.budget(question), intents.category(question)
    low = question.lower()
    brand = next((x for x in sorted({p["brand"] for p in catalog}, key=len, reverse=True)
                  if re.search(rf"\b{re.escape(x.lower())}\b", low)), None)
    if not catalog or not (b or cat or brand) or (not b and SPECIFIC.search(question)):
        return None
    lo, hi = b or (0, None)
    pool = [p for p in catalog if (not cat or p["category"] == cat) and (not brand or p["brand"] == brand)]
    found = sorted((p for p in pool if lo <= p["currentPrice"]["cents"] and (hi is None or p["currentPrice"]["cents"] <= hi)),
                   key=lambda p: p["currentPrice"]["cents"])
    what = f"montres {CATEGORY_LABEL[cat]}" if cat and cat != "BRACELET" else "bracelets" if cat else "montres"
    if brand:
        what += f" {brand}"
    span = ("" if not b else f" entre {euros(lo)} et {euros(hi)}" if lo and hi else f" à moins de {euros(hi)}" if hi
            else f" à partir de {euros(lo)}")
    if not found:
        cheapest = min(pool, key=lambda p: p["currentPrice"]["cents"], default=None)
        return (f"Je n'ai pas de {what}{span} pour le moment."
                + (f" Le modèle le plus abordable est la **{cheapest['brand']} {cheapest['name']}** à "
                   f"{euros(cheapest['currentPrice']['cents'])}." if cheapest else ""), [cheapest] if cheapest else [])
    shown = found[:4]
    return (f"J'ai **{len(found)} {what}**{span}. " + ("Voici les moins chères :" if len(found) > len(shown) else
            "Les voici :" if len(found) > 1 else "La voici :"), shown)


def prompt(question: str, history: list[dict], hits: list[dict], stock: str | None) -> list[dict]:
    ctx = "\n\n".join(f"[{i}] {h['title']}\n{h['content'][:450]}" for i, h in enumerate(hits, 1)) or "(vide)"
    if stock:
        ctx += "\n\nEN DIRECT : " + stock
    turns = [{"role": t["role"], "content": t["content"][:300]} for t in history[-2:]]
    return [{"role": "system", "content": SYSTEM + "\n\nCONTEXTE :\n" + ctx}, *turns,
            {"role": "user", "content": question}]


def sources(hits: list[dict]) -> list[dict]:
    """Passages numérotés comme dans la consigne (renvois [n]) ; url null pour une section de FAQ sans lien."""
    return [{"n": i, "title": h["title"], "url": h["url"], "kind": h["kind"]} for i, h in enumerate(hits, 1)]


async def prepare(state, question: str, history: list[dict], session: str | None, ip: str) -> Answer:
    if not state.ready:
        raise ApiError(503, "ASSISTANT_STARTING", "L'assistant se prépare (téléchargement du modèle), réessayez dans un instant")
    if (text := await order_data(state, question, session, ip)) is not None:
        log(logger, logging.INFO, "chat_question", path="orders", signed_in=bool(session))
        return Answer(text=text)
    if found := by_catalog(state, question):
        text, products = found
        log(logger, logging.INFO, "chat_question", path="catalog", cards=len(products))
        return Answer(text=text, cards=await fresh_cards(state, products))
    hits: list[dict] = []
    if settings.answer_mode != "llm":
        # Mode rapide : le texte intégral suffit souvent (quelques ms) ; l'embedding (0,2 à 3 s sur CPU chargé)
        # n'est calculé que s'il ne donne pas de réponse
        hits = (await repo.search_text(state.pool, question, 2))
        if not extract.best(question, hits):
            hits = []
    if not hits:
        [qv] = await state.ollama.embed([question], kind="query")
        hits = (await repo.search(state.pool, qv, question, settings.top_k))[:2]
    stock, cards = None, []
    if hits and hits[0]["kind"] == "product":
        cards = await fresh_cards(state, [{"productId": hits[0]["ref"]}])
        if cards:
            n = cards[0]["available"]
            stock = (f"{hits[0]['title']} : {'en rupture de stock' if n is not None and n <= 0 else 'en stock'}, "
                     f"prix actuel {euros(cards[0]['currentPrice']['cents'])}.")
    if settings.answer_mode == "llm":
        log(logger, logging.INFO, "chat_question", path="llm", hits=len(hits), cards=len(cards))
        return Answer(sources=sources(hits), cards=cards, messages=prompt(question, history, hits, stock))
    log(logger, logging.INFO, "chat_question", path="extract", hits=len(hits), cards=len(cards))
    return extractive(question, hits, cards)


OUT_OF_SCOPE = ("Je n'ai pas trouvé de réponse à cette question. Je réponds sur nos montres (prix, stock, "
                "caractéristiques), la livraison, les retours, le paiement, la garantie et vos commandes. "
                "Pour le reste, le service client vous répond à support@watchstore.local.")


def extractive(question: str, hits: list[dict], cards: list[dict]) -> Answer:
    """Mode rapide : phrases exactes du meilleur passage (services/extract.py) ; fiche produit en direct si c'est une montre."""
    found = extract.best(question, hits)
    if not found:
        return Answer(text=OUT_OF_SCOPE)
    hit, phrases = found
    n = hits.index(hit) + 1
    src = [x for x in sources(hits) if x["n"] == n]
    if hit["kind"] == "product":
        card = next((c for c in cards if c["url"] == hit["url"]), None)
        facts = [p for p in phrases if not p.startswith(("Prix", "Référence"))]
        live = ""
        if card:
            a = card["available"]
            live = (f" Prix actuel : **{euros(card['currentPrice']['cents'])}**, "
                    + ("en rupture de stock." if a is not None and a <= 0 else "en stock, expédiée sous 48 h."))
        return Answer(sources=src, cards=[card] if card else [],
                      text=f"**{hit['title']}** : " + " ; ".join(f.rstrip(".") for f in (facts or phrases)) + "." + live)
    return Answer(sources=src, text=" ".join(phrases) + f" [{n}]")


async def generate(state, messages: list[dict]) -> AsyncIterator[str]:
    """Génération en flux, MAX_CONCURRENT à la fois (le CPU ne suit pas plus) ; BusyError après QUEUE_TIMEOUT_S.
    Le créneau est rendu dans finally, y compris quand le navigateur ferme la connexion en cours de route."""
    try:
        await asyncio.wait_for(state.slots.acquire(), settings.queue_timeout_s)
    except TimeoutError:
        raise BusyError from None
    try:
        async for t in state.ollama.chat(messages):
            yield t
    finally:
        state.slots.release()


class BusyError(Exception):
    pass
