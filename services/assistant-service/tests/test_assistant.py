"""Règles de l'assistant (services/assistant-service), sans Ollama, sans base et sans shop.

Vérifie : découpage de la FAQ par section (titre, lien « lien: » retiré du texte) ; texte d'une fiche produit (prix,
promotion, caractéristiques, pas de stock) ; détection des intentions (référence, e-mail, « ma commande ») ;
fiches produits et stock lus à shop (affichées seulement si la question porte sur des montres), commandes du client connecté, suivi e-mail + référence, client non connecté ;
consigne envoyée au modèle (passages numérotés, données en direct, 6 derniers échanges) ; sources dédoublonnées ;
route /api/assistant/chat en Server-Sent Events (sources, token, done) et 503 tant que l'index n'est pas prêt ;
limite de débit (429) ; ré-indexation : seuls les passages modifiés sont ré-encodés ; budget et catégorie : filtre
exact du catalogue (by_budget) et message quand rien ne correspond.
Lancement : cd services/assistant-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q.
"""
import asyncio
import os

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # contenu inutilisé : aucune route ne vérifie de JWT
import pytest  # noqa: E402
from app import main  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.security import rate_limit  # noqa: E402
from app.services import chat_service, indexer, intents  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

PRODUCT = {"productId": "WS-000001", "name": "PRX Powermatic 80", "brand": "Tissot", "collectionName": "PRX",
           "category": "AUTOMATIQUE", "gender": "HOMME", "description": "Boîtier intégré années 70.", "tags": ["acier"],
           "price": {"cents": 72500}, "currentPrice": {"cents": 65000},
           "attributes": {"__typename": "AutomaticAttributes", "calibre": "Powermatic 80", "reserveMarcheH": 80,
                          "verre": None}}


class FakeShop:
    def __init__(self, *, stock=3, orders=None, lookup=None):
        self.stock, self.orders, self.found, self.calls = stock, orders, lookup, []

    async def products(self):
        return [PRODUCT]

    async def product(self, pid):
        self.calls.append(("product", pid))
        return {**PRODUCT, "available": self.stock}

    async def my_orders(self, session, ip):
        self.calls.append(("orders", session))
        return self.orders

    async def lookup(self, email, ref, ip):
        self.calls.append(("lookup", email, ref))
        return self.found


class FakeOllama:
    embed_model, chat_model = "nomic-embed-text", "qwen2.5:1.5b"

    def __init__(self):
        self.embedded, self.prompts = [], []

    async def embed(self, texts, kind="document"):
        self.embedded += texts
        return [[0.1, 0.2, 0.3] for _ in texts]

    async def chat(self, messages):
        self.prompts.append(messages)
        for t in ["La livraison ", "est offerte [1]."]:
            yield t


class FakePool:
    def __init__(self):
        self.rows: dict[str, str] = {}

    async def fetch(self, sql, *args):
        if "ts_rank(c.tsv" in sql and "row_number" not in sql:   # texte intégral seul : rien, on passe aux vecteurs
            return []
        if "content_hash" in sql:
            return [{"id": k, "content_hash": v} for k, v in self.rows.items()]
        return [{"id": "faq:livraison-retours#delais", "kind": "faq", "title": "Délais et frais de livraison",
                 "url": "/commande", "content": "Délais et frais de livraison\nLa livraison est offerte.", "ref": None,
                 "score": 0.03},
                {"id": "product:WS-000001", "kind": "product", "title": "Tissot PRX Powermatic 80",
                 "url": "/montre/WS-000001", "content": "Prix : 650,00 €", "ref": "WS-000001", "score": 0.02}]

    async def executemany(self, sql, rows):
        for r in rows:
            self.rows[r[0]] = r[6]

    async def execute(self, sql, *args):
        return "DELETE 0"

    async def fetchval(self, sql, *args):
        return len(self.rows)


def state(**kw):
    s = main.app.state
    s.shop, s.ollama, s.pool = kw.get("shop", FakeShop()), FakeOllama(), FakePool()
    s.ready, s.phase, s.chunks = kw.get("ready", True), "ready", 2
    s.slots = asyncio.Semaphore(1)
    return s


@pytest.fixture(autouse=True)
def _reset():
    rate_limit._hits.clear()


def test_faq_sections_and_links(tmp_path):
    (tmp_path / "a.md").write_text("# Titre\nintro ignorée\n\n## Retours gratuits\nSous 30 jours.\nlien: /suivi\n\n## Vide\n")
    [c] = indexer.faq_chunks(tmp_path)
    assert c["id"] == "faq:a#retours-gratuits" and c["url"] == "/suivi"
    assert "lien:" not in c["content"] and c["content"].startswith("Retours gratuits\nSous 30 jours.")


def test_real_knowledge_base_is_indexable():
    chunks = indexer.faq_chunks()
    assert len(chunks) >= 15 and len({c["id"] for c in chunks}) == len(chunks)


def test_product_chunk_has_price_promo_and_attributes_but_no_stock():
    c = indexer.product_chunk(PRODUCT)
    assert c["id"] == "product:WS-000001" and c["url"] == "/montre/WS-000001" and c["ref"] == "WS-000001"
    assert "650,00 € au lieu de 725,00 € (promotion)" in c["content"]
    assert "calibre : Powermatic 80" in c["content"] and "verre" not in c["content"]
    assert "stock" not in c["content"].lower()


def test_intents():
    assert intents.order_ref("où en est ws-2026-000123 ?") == "WS-2026-000123"
    assert intents.email("mon mail : Jean.Dupont@Example.com merci") == "jean.dupont@example.com"
    assert intents.about_orders("Où en est ma commande ?") and intents.about_orders("je n'ai pas reçu mon colis")
    assert not intents.about_orders("Quels sont les délais de livraison ?")


async def test_orders_of_signed_in_customer_and_anonymous():
    orders = [{"order_ref": "WS-2026-000007", "status": "shipped", "total_cents": 65000, "created_at": "2026-12-01T10:00:00Z"}]
    s = state(shop=FakeShop(orders=orders))
    live = await chat_service.order_data(s, "Où en est ma commande ?", "tok", "1.2.3.4")
    assert "**WS-2026-000007** du 2026-12-01 : expédiée, en cours de livraison, 650,00 €" in live
    s = state(shop=FakeShop())
    live = await chat_service.order_data(s, "Où en est ma commande ?", None, "1.2.3.4")
    assert "connectez-vous" in live and s.shop.calls == []


async def test_lookup_needs_ref_and_email():
    found = {"status": "delivered", "total_cents": 9500, "created_at": "2026-11-20T09:00:00Z"}
    s = state(shop=FakeShop(lookup=found))
    live = await chat_service.order_data(s, "suivi WS-2026-000042 avec a@b.fr", None, "1.2.3.4")
    assert s.shop.calls == [("lookup", "a@b.fr", "WS-2026-000042")] and "**livrée**" in live


def test_chat_streams_server_sent_events_fast_mode():
    s = state()   # TestClient sans « with » : lifespan non lancé, l'état reste celui des doubles
    r = TestClient(main.app).post("/api/assistant/chat", json={"question": "La livraison est-elle offerte ?"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    body = r.text
    assert body.index("event: sources") < body.index("event: token") < body.index("event: done")
    assert "La livraison est offerte." in body and s.ollama.prompts == []      # mode rapide : aucun appel au modèle


def test_chat_llm_mode_streams_the_model(monkeypatch):
    monkeypatch.setattr(settings, "answer_mode", "llm")
    s = state()
    body = TestClient(main.app).post("/api/assistant/chat", json={"question": "Délais de livraison ?"}).text
    assert '"t": "est offerte [1]."' in body and len(s.ollama.prompts[0]) == 2   # prompt court
    assert s.slots._value == 1  # créneau rendu


def test_chat_not_ready_and_rate_limit(monkeypatch):
    state(ready=False)
    client = TestClient(main.app)
    r = client.post("/api/assistant/chat", json={"question": "Délais de livraison ?"})
    assert r.status_code == 503 and r.json()["code"] == "ASSISTANT_STARTING"
    monkeypatch.setattr(settings, "chat_per_ip_per_5min", 1)
    rate_limit._hits.clear()
    state()
    assert client.post("/api/assistant/chat", json={"question": "a"}).status_code == 200
    r = client.post("/api/assistant/chat", json={"question": "b"})
    assert r.status_code == 429 and "Retry-After" in r.headers


async def test_reindex_only_embeds_changed_chunks():
    s = state()
    first = await indexer.reindex(s)
    assert first["embedded"] == first["chunks"] > 15
    s.ollama.embedded.clear()
    again = await indexer.reindex(s)
    assert again["embedded"] == 0 and s.ollama.embedded == []


def test_budget_and_category():
    assert intents.budget("une montre à moins de 500 € ?") == (0, 50000)
    assert intents.budget("budget 1 200 euros") == (0, 120000)
    assert intents.budget("entre 600 et 300€") == (30000, 60000)
    assert intents.budget("plus de 2000") == (200000, None)
    assert intents.budget("quels délais ?") is None
    assert intents.category("une automatique pas chère") == "AUTOMATIQUE"
    assert intents.category("une montre avec bracelet cuir") is None
    assert intents.category("un bracelet cuir 20 mm") == "BRACELET"


def test_smalltalk_answers_without_the_model():
    assert intents.smalltalk("Bonjour !").startswith("Bonjour ! Je suis Léa")
    assert intents.smalltalk("merci beaucoup") and intents.smalltalk("Au revoir")
    assert intents.smalltalk("Bonjour, où est ma commande ?") is None
    s = state()
    r = TestClient(main.app).post("/api/assistant/chat", json={"question": "Salut"})
    assert "Je suis Léa" in r.text and s.ollama.prompts == []


def test_prompt_is_short():
    hits = [{"title": "Livraison", "content": "x" * 2000, "url": "/commande", "kind": "faq"}]
    history = [{"role": "user", "content": "y" * 1000} for _ in range(10)]
    msgs = chat_service.prompt("Et la livraison ?", history, hits, "PRX : en stock")
    assert len(msgs) == 4 and len(msgs[0]["content"]) < 1200 and "EN DIRECT : PRX : en stock" in msgs[0]["content"]
    assert all(len(m["content"]) <= 300 for m in msgs[1:3]) and msgs[-1]["content"] == "Et la livraison ?"


async def test_catalog_answers_directly_without_the_model():
    s = state()
    cheap = {**PRODUCT, "productId": "WS-000002", "name": "Seiko 5", "brand": "Seiko", "currentPrice": {"cents": 29000}}
    quartz = {**cheap, "productId": "WS-000003", "category": "QUARTZ", "currentPrice": {"cents": 9900}}
    s.catalog = [PRODUCT, cheap, quartz]
    text, found = chat_service.by_catalog(s, "une automatique à moins de 500 € ?")
    assert [p["productId"] for p in found] == ["WS-000002"] and "à moins de 500,00 €" in text
    text, found = chat_service.by_catalog(s, "une automatique à moins de 100 € ?")
    assert "pas de montres automatiques" in text and found[0]["productId"] == "WS-000002"
    assert chat_service.by_catalog(s, "la montre automatique est-elle étanche ?") is None   # question précise : modèle
    assert chat_service.by_catalog(s, "délais ?") is None
    text, found = chat_service.by_catalog(s, "Avez-vous des Seiko ?")
    assert "montres Seiko" in text and {p["brand"] for p in found} == {"Seiko"}
    ans = await chat_service.prepare(s, "vos montres à quartz", [], None, "1.2.3.4")
    assert ans.messages is None and ans.cards[0]["productId"] == "WS-000001" and s.ollama.embedded == []


def test_extractive_answer_picks_the_right_sentence_and_rejects_off_topic():
    from app.services import extract
    faq = indexer.faq_chunks()
    by_title = {c["title"]: c | {"url": None} for c in faq}
    hit = by_title["Délais et frais de livraison"]
    _, phrases = extract.best("Quels sont les délais de livraison en Belgique ?", [hit])
    assert any("3 à 6 jours ouvrés en Belgique" in p for p in phrases)
    _, phrases = extract.best("Quelle étanchéité pour nager ?", [by_title["Étanchéité"]])
    assert phrases[0].startswith("Pour nager, il faut une montre étanche à 100 m")
    assert extract.best("Qui a gagné la coupe du monde 2018 ?", [by_title["Retours et échanges"]]) is None
    ans = chat_service.extractive("Combien coûte la livraison ?", [hit], [])
    assert ans.messages is None and "offerte" in ans.text and ans.text.endswith("[1]")
