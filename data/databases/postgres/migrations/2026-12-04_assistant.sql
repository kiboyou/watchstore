-- =====================================================================
-- Assistant de la boutique (chatbot RAG) : schéma assistant
-- Passages indexés (FAQ et fiches produits) et leur vecteur d'embedding (pgvector), plus une colonne tsvector pour
-- la recherche en texte intégral : la recherche hybride est faite par services/assistant-service
-- (app/repositories/chunks_repository.py). Aucune donnée client : les commandes et le stock sont lus en direct.
-- MIGRATION d'une base existante (copie de sql/12_assistant.sql) : après make db-add-schema NAME=assistant,
-- psql -U postgres -d <base> -f migrations/2026-12-04_assistant.sql (en superutilisateur, pour l'extension).
-- L'extension vector vient de l'image PostgreSQL du projet (data/databases/postgres/Dockerfile) : make build s=postgres.
-- Vecteur sans dimension fixe : changer EMBED_MODEL ré-encode tout (empreinte modèle + texte) sans migration ;
-- pas d'index ANN : quelques centaines de passages, un parcours séquentiel prend moins d'une milliseconde.
-- =====================================================================
CREATE EXTENSION IF NOT EXISTS vector SCHEMA assistant;

SET ROLE svc_assistant;
SET search_path = assistant;

CREATE TABLE IF NOT EXISTS chunks (
  id            text PRIMARY KEY,                 -- faq:<fichier>#<section> ou product:<productId>
  kind          text NOT NULL CHECK (kind IN ('faq', 'product')),
  title         text NOT NULL,
  url           text,                             -- lien affiché sous la réponse (/montre/WS-000001, /suivi...)
  ref           text,                             -- productId pour kind = product (stock lu en direct)
  content       text NOT NULL,
  content_hash  text NOT NULL,                    -- sha256(modèle d'embedding + texte) : ré-encodage seulement si changé
  embedding     vector NOT NULL,
  tsv           tsvector GENERATED ALWAYS AS (to_tsvector('french', title || ' ' || content)) STORED,
  updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON chunks USING gin (tsv);

RESET ROLE;
