"""Table assistant.chunks : passages indexés (FAQ et fiches produits) avec leur vecteur pgvector.

Recherche hybride : les 20 plus proches voisins (distance cosinus <=> de pgvector) et les 20 meilleurs en texte intégral
(tsvector « french », mots reliés par OU), fusionnés par rang réciproque (RRF, k = 60). Le texte intégral rattrape ce
que le petit modèle d'embeddings rate (références, noms de calibre, marques) ; les vecteurs, les paraphrases.
Le vecteur est passé en texte « [x,y,...] » puis converti (::vector) : pas de codec asyncpg à enregistrer.
Table : data/databases/postgres/sql/12_assistant.sql.
"""

RRF = """
WITH v AS (SELECT id, row_number() OVER (ORDER BY embedding <=> $1::vector) AS r
           FROM chunks ORDER BY embedding <=> $1::vector LIMIT 20),
     q AS (SELECT to_tsquery('french', replace(plainto_tsquery('french', $2)::text, '&', '|')) AS q),
     k AS (SELECT id, row_number() OVER (ORDER BY ts_rank(tsv, q.q) DESC) AS r
           FROM chunks, q WHERE tsv @@ q.q ORDER BY ts_rank(tsv, q.q) DESC LIMIT 20)
SELECT c.id, c.kind, c.title, c.url, c.content, c.ref,
       coalesce(1.0 / (60 + v.r), 0) + coalesce(1.0 / (60 + k.r), 0) AS score
FROM chunks c LEFT JOIN v ON v.id = c.id LEFT JOIN k ON k.id = c.id
WHERE v.id IS NOT NULL OR k.id IS NOT NULL
ORDER BY score DESC LIMIT $3
"""


def vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


async def hashes(pool) -> dict[str, str]:
    return {r["id"]: r["content_hash"] for r in await pool.fetch("SELECT id, content_hash FROM chunks")}


async def upsert(pool, rows: list[dict]) -> None:
    await pool.executemany(
        """INSERT INTO chunks (id, kind, title, url, ref, content, content_hash, embedding, updated_at)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8::vector, now())
           ON CONFLICT (id) DO UPDATE SET kind = EXCLUDED.kind, title = EXCLUDED.title, url = EXCLUDED.url,
             ref = EXCLUDED.ref, content = EXCLUDED.content, content_hash = EXCLUDED.content_hash,
             embedding = EXCLUDED.embedding, updated_at = now()""",
        [(r["id"], r["kind"], r["title"], r["url"], r.get("ref"), r["content"], r["hash"], vec(r["embedding"]))
         for r in rows])


async def delete_except(pool, kind: str, keep: list[str]) -> int:
    res = await pool.execute("DELETE FROM chunks WHERE kind = $1 AND NOT (id = ANY($2::text[]))", kind, keep)
    return int(res.split()[-1])


async def count(pool) -> int:
    return await pool.fetchval("SELECT count(*) FROM chunks")


async def search(pool, embedding: list[float], text: str, k: int) -> list[dict]:
    return [dict(r) for r in await pool.fetch(RRF, vec(embedding), text, k)]


TEXT_ONLY = """
WITH q AS (SELECT to_tsquery('french', replace(plainto_tsquery('french', $1)::text, '&', '|')) AS q)
SELECT c.id, c.kind, c.title, c.url, c.content, c.ref, ts_rank(c.tsv, q.q) AS score
FROM chunks c, q WHERE c.tsv @@ q.q ORDER BY score DESC LIMIT $2
"""


async def search_text(pool, text: str, k: int) -> list[dict]:
    """Texte intégral seul (quelques ms, sans embedding) : essayé d'abord par le mode rapide."""
    return [dict(r) for r in await pool.fetch(TEXT_ONLY, text, k)]
