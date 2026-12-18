# Service assistant (Python / FastAPI) : assistante du service client de la boutique (chatbot RAG)

Créé par `make new-service` (modèle `scripts/templates/python`), puis écrit à la main. « Léa » répond aux clients de la
boutique [`ui/storefront/`](../../ui/storefront/README.md) sur les montres, les prix, le stock, la livraison, les
retours, la garantie et le suivi de leurs commandes. Tout tourne **en local** : modèles Ollama sur CPU, recherche
vectorielle dans PostgreSQL (pgvector). Aucune donnée ne sort de la machine.

| | |
|---|---|
| Contrat | [`contracts/openapi/assistant.v1.yaml`](../../contracts/openapi/assistant.v1.yaml) (serveur `http://localhost:8090/api`) |
| Données | PostgreSQL, schéma `assistant` (rôle `svc_assistant`) : table `chunks` (texte, `vector`, `tsvector`) |
| Modèles | Ollama : `nomic-embed-text` (embeddings) ; `qwen2.5:1.5b` seulement en mode `llm` (réponses rédigées) |
| Temps de réponse | **< 0,3 s** mesuré en mode rapide (par défaut), pile `make up-all` lancée ; 10 à 30 s en mode `llm` sur CPU |
| Exposition | `/api/assistant/...` relayé par `storefront` (port `STOREFRONT_PORT`, 8090) ; **pas de route Traefik** |
| Profil Compose | `assistant` (`make up-assistant`), hors de `make up-all` : environ 0,9 Go de RAM en plus (mode rapide) |
| Transverse | `libs/python/watchstore_common` (app_factory, erreurs, logs, traces, métriques) |

## 1. Présentation et rôle

Un chatbot RAG (*Retrieval-Augmented Generation*) : le modèle de langue ne répond pas « de mémoire ». Pour chaque
question, le service :

1. **cherche** les passages utiles dans la base de connaissances (FAQ de la boutique et fiches des montres) ;
2. **ajoute des données en direct**, jamais indexées car elles changent tout le temps : stock et prix actuels des
   montres trouvées, commandes du client connecté, suivi d'une commande par e-mail + référence ;
3. **demande au modèle** de rédiger la réponse à partir de ce seul contexte, en citant ses sources `[n]` ;
4. **renvoie la réponse en flux** (Server-Sent Events) : le texte s'affiche mot à mot, suivi des liens vers les fiches.

Ce que l'assistante ne fait pas : passer commande, modifier un compte, voir les commandes d'un autre client. Elle n'a
pas plus de droits que le navigateur du client (elle appelle l'API publique de `shop`, avec le cookie du client).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  B["Navigateur<br/>bulle + page /assistant"] -->|"POST /api/assistant/chat (SSE)"| N["storefront (Nginx :8090)"]
  N -->|"/api/assistant/"| A["assistant :8000"]
  N -->|"/api/"| S["shop :8000"]
  A -->|"embed, chat (HTTP)"| O["ollama :11434<br/>qwen2.5 + nomic-embed"]
  A -->|"recherche hybride (SQL)"| PG[("PostgreSQL<br/>schéma assistant + pgvector")]
  A -->|"catalogue, stock, commandes<br/>(cookie du client relayé)"| S
  S --> C["catalog, inventory, orders"]
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | Nginx de `storefront`, `location /api/assistant/` (résolu à la demande : sans le profil, 502 et widget caché) | HTTP, SSE |
| Sortant | Ollama `POST /api/embed`, `POST /api/chat` (flux NDJSON), `GET /api/tags`, `POST /api/pull` | HTTP |
| Sortant | `shop` : `GET /api/products`, `/api/products/{id}`, `/api/account/orders` (cookie), `/api/orders/lookup` | HTTP |
| Sortant | PostgreSQL, rôle `svc_assistant` | SQL |
| Entrant | Prometheus (`prometheus.scrape=true`, port 8000) | HTTP |

## 3. Structure détaillée

```
services/assistant-service/
├── compose.yaml              services assistant et ollama (profil assistant), volume ollamadata, limites mémoire
├── Dockerfile                image Python commune (SERVICE_DIR)
├── requirements.txt          FastAPI, asyncpg, httpx : aucune bibliothèque d'IA (Ollama est appelé en HTTP)
├── app/
│   ├── main.py               création de l'app, lifespan, tâche de fond (modèles, indexation toutes les 10 min)
│   ├── core/config.py        variables d'environnement (modèles, TOP_K, NUM_CTX, limites)
│   ├── routers/assistant.py  GET /api/assistant/status, POST /api/assistant/chat (SSE)
│   ├── schemas/              ChatRequest ; contract_models.py généré depuis le contrat (make gen)
│   ├── services/
│   │   ├── indexer.py        FAQ (sections ##) + catalogue -> passages -> embeddings -> pgvector
│   │   ├── intents.py        règles : référence, e-mail, « ma commande », budget, catégorie, politesses
│   │   ├── extract.py        mode rapide : phrases du passage qui répondent à la question
│   │   └── chat_service.py   recherche, données en direct, consigne système, génération (1 à la fois)
│   ├── clients/              ollama_client.py, shop_client.py
│   ├── repositories/         chunks_repository.py : upsert, purge, recherche hybride RRF
│   ├── security/rate_limit.py  20 questions / 5 min / adresse IP
│   └── knowledge/            base de connaissances en Markdown (livraison-retours.md, boutique.md)
└── tests/test_assistant.py   15 tests sans Ollama, sans base, sans shop
```

## 4. Fonctionnement technique et fonctionnel

**Indexation.** Au démarrage, le service télécharge les modèles absents (phase `pulling`, une seule fois : le volume
`ollamadata` les garde), puis découpe la FAQ (une section `##` = un passage) et le catalogue (une montre = un passage :
marque, nom, catégorie, prix, promotion, description, caractéristiques). Chaque passage est encodé par
`nomic-embed-text` et rangé dans `assistant.chunks`. Une empreinte (modèle + texte) évite de ré-encoder ce qui n'a pas
changé : la ré-indexation toutes les 10 minutes ne coûte presque rien. Les montres retirées sont effacées.

**Recherche hybride.** Les 20 plus proches voisins (distance cosinus de pgvector) et les 20 meilleurs résultats en texte
intégral (`tsvector` français) sont fusionnés par rang réciproque (RRF). Le texte intégral rattrape les mots exacts
(marque, calibre, référence) que le petit modèle d'embeddings rate ; les vecteurs rattrapent les paraphrases
(« ça arrive quand ? » trouve « Délais de livraison »). Pas d'index ANN : quelques dizaines de passages.

**Données en direct.** Le code décide, pas le modèle (un modèle de 1,5 milliard de paramètres appelle mal des outils) :

| Situation | Donnée ajoutée au contexte |
|---|---|
| Budget dans la question (« moins de 500 € », « entre 300 et 600 € ») | montres du catalogue dans la fourchette, filtrées par le code (et par catégorie si elle est citée), les moins chères d'abord ; sinon « aucune », avec la moins chère |
| Une montre figure dans les passages trouvés | stock et prix actuels (fiche `shop`), « rupture » ou « n'est plus en vente » |
| Question sur « ma commande », « mon colis », « où en est »..., client connecté | ses 5 dernières commandes (statut, total, date) |
| Référence `WS-AAAA-NNNNNN` **et** e-mail dans la question | suivi sans compte (`/api/orders/lookup`, mêmes règles que la page Suivi) |
| Question sur une commande, client non connecté | consigne : proposer la connexion ou la page « Suivre ma commande » |

**Trois façons de répondre, choisies par le code** (objectif : moins de 3 secondes sur un CPU partagé) :

| Question | Réponse | Temps |
|---|---|---|
| Politesses (« bonjour », « merci ») | texte fixe | immédiat |
| Commandes, budget, catégorie, marque (« des Seiko ? », « automatique à moins de 500 € ») | texte écrit par le code + fiches produits (photo, prix, stock en direct, ajout au panier) | < 0,3 s |
| Question ouverte (livraison, retours, garantie, entretien, caractéristique d'une montre) | **mode rapide** (`ASSISTANT_ANSWER_MODE=extract`, défaut) : les phrases exactes du passage trouvé qui recoupent la question (`services/extract.py`) ; aucun recoupement suffisant : message de recentrage | < 0,3 s |
| idem, `ASSISTANT_ANSWER_MODE=llm` | réponse rédigée par `qwen2.5:1.5b` (prompt court : 2 passages, 1 à 3 phrases) | 10 à 30 s sur CPU chargé |

Pourquoi le mode rapide par défaut : sur un processeur partagé avec Kafka, Spark et les bases, un modèle local lit le
contexte à 30-90 tokens/s ; même avec un prompt de 300 tokens, le premier mot arrive après plusieurs secondes, et le
modèle 1,5b invente parfois (stock, hors sujet). Les phrases de la FAQ sont écrites pour le client : les rendre telles
quelles est instantané et sans invention. Le texte intégral est essayé d'abord ; l'embedding (pgvector) n'est calculé
que s'il ne suffit pas.

**Mémoire.** Ollama limité à 1 Go (`OLLAMA_MEM_LIMIT`, 0,8 Go mesuré : seul le modèle d'embeddings est chargé), le
service à 256 Mo. En mode `llm` : `OLLAMA_MEM_LIMIT=2560m`. Modèles gardés chargés 4 h (`OLLAMA_KEEP_ALIVE`) et
préchauffés au démarrage : pas de rechargement entre deux questions.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant N as Navigateur
  participant A as assistant
  participant O as Ollama
  participant P as PostgreSQL
  participant S as shop
  N->>A: POST /api/assistant/chat {question, history} + cookie
  A->>O: embed(question)
  A->>P: recherche hybride (pgvector + tsvector)
  A->>S: stock des montres trouvées, commandes (cookie)
  A-->>N: event: sources
  A->>O: chat (stream)
  loop morceaux
    O-->>A: texte
    A-->>N: event: token
  end
  A-->>N: event: done
```

## 6. Démarrage et exécution

```bash
make up-assistant          # ajoute ollama + assistant à la pile déjà lancée (make up ou make up-all)
make logs s=assistant      # model_pull_started / model_pull_done, puis reindex_done {chunks, embedded}
curl -s localhost:8090/api/assistant/status   # {"ready": true, "phase": "ready", "chunks": 53, ...}
```

Premier lancement : téléchargement de l'image Ollama (environ 3,5 Go) et des modèles (environ 1,3 Go), une seule fois.

**Base existante** (volume `pgdata` créé avant l'assistant) : l'image PostgreSQL du projet contient pgvector
([`data/databases/postgres/Dockerfile`](../../data/databases/postgres/Dockerfile)), puis :

```bash
make build s=postgres && docker compose up -d postgres
make db-add-schema NAME=assistant
docker compose exec -T postgres psql -U postgres -d watchstore < data/databases/postgres/migrations/2026-12-04_assistant.sql
```

Tests : `cd services/assistant-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q` (aussi dans `make test` et la CI).

## 7. Exemples pratiques

```bash
curl -N localhost:8090/api/assistant/chat -H 'Content-Type: application/json' \
  -d '{"question": "Quels sont les délais de livraison en Belgique ?"}'
# event: sources  data: [{"n": 1, "title": "Délais et frais de livraison", "url": "/commande", "kind": "faq"}, ...]
# event: token    data: {"t": "La livraison"} ... event: done
```

| Question | Ce qui se passe |
|---|---|
| « Une montre automatique à moins de 500 € ? » | fiches retrouvées, stock et prix actuels ajoutés, liens vers les fiches |
| « Où en est ma commande ? » (connecté) | commandes du client lues à `shop` avec son cookie |
| « Suivi WS-2026-000042, mon e-mail est a@b.fr » | suivi sans compte |
| « Quelle étanchéité pour nager ? » | passage FAQ « Étanchéité » |
| « Quelle est la capitale du Pérou ? » | recentrage poli sur la boutique |

## 8. Guide de navigation et de maintenance

- **Modifier ce que sait l'assistante** : éditer `app/knowledge/*.md` (une section `##` par sujet, ligne `lien: /page`
  facultative), puis `make restart s=assistant` ; seules les sections modifiées sont ré-encodées.
- **Meilleures réponses** : `ASSISTANT_CHAT_MODEL=qwen2.5:3b` et `OLLAMA_MEM_LIMIT=3584m` dans `.env` (1 Go de RAM en
  plus, réponses environ deux fois plus lentes). Changer `ASSISTANT_EMBED_MODEL` ré-encode tout automatiquement.
- **Consigne de l'assistante** : `SYSTEM` dans `app/services/chat_service.py`.
- **Nouvelle donnée en direct** : une règle dans `services/intents.py`, un appel dans `clients/shop_client.py`, une
  ligne dans `live_data()` de `chat_service.py`, et un test.
- **Couper l'assistante** : `docker compose --profile assistant stop ollama assistant` ; la bulle disparaît d'elle-même.
