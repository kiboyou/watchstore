-- Refus de paiement par carte (anti-fraude par carte) sur une base existante. Même contenu que sql/11_shop.sql.
-- Lancement (superutilisateur) :
--   docker compose exec -T postgres psql -U postgres -d watchstore < data/databases/postgres/migrations/2026-12-05_shop_card_failures.sql
SET ROLE svc_shop;
SET search_path = shop;
CREATE TABLE IF NOT EXISTS card_failures (
  fingerprint  char(64) NOT NULL,
  failed_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_card_failures ON card_failures (fingerprint, failed_at DESC);
RESET ROLE;
