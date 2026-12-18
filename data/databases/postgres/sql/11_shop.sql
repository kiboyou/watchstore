-- =====================================================================
-- Service Boutique (site marchand) : schéma shop
-- Comptes clients FACULTATIFS : on peut commander en invité avec son e-mail. Les commandes sont rattachées
-- au client (orders.customers) par l'e-mail ; créer un compte plus tard avec le même e-mail retrouve l'historique.
-- Ces comptes sont séparés des comptes de la console (schéma auth) : un client n'a jamais de jeton staff.
-- Exécuté une fois par init/00_roles_and_schemas.sh (volume vide), sous le rôle svc_shop : le schéma shop doit
-- figurer dans PG_SERVICE_SCHEMAS et SHOP_DB_PWD dans le .env (sinon l'init échoue sur SET ROLE svc_shop).
-- Produit : tables accounts (e-mail unique en minuscules, hachage scrypt) et sessions (empreinte SHA-256 du jeton,
-- expiration, suppression en cascade avec le compte), index idx_sessions_expiry. IF NOT EXISTS : rejouable.
-- Utilisé par services/shop-service (rôle svc_shop) ; aucune outbox, donc aucun événement Kafka. Lu par backup_ro.
-- Base existante : make db-add-schema NAME=shop puis migrations/2026-11-03_shop_fraude.sql.
-- =====================================================================
SET ROLE svc_shop;
SET search_path = shop;

CREATE TABLE IF NOT EXISTS accounts (
  account_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email         text NOT NULL UNIQUE CHECK (email = lower(email)),
  password_hash text NOT NULL,                              -- scrypt (sel aléatoire), jamais le mot de passe
  first_name    text NOT NULL,
  last_name     text NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- Session = jeton opaque dans un cookie HttpOnly ; seule son empreinte SHA-256 est stockée.
CREATE TABLE IF NOT EXISTS sessions (
  token_hash  text PRIMARY KEY,
  account_id  uuid NOT NULL REFERENCES accounts ON DELETE CASCADE,
  expires_at  timestamptz NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions (expires_at);

-- Paiements refusés par carte (empreinte SHA-256 calculée par le navigateur, jamais le numéro) : 3 refus en 30 min
-- bloquent la carte 30 min, même si l'e-mail change (services/shop-service/app/services/card_guard.py).
CREATE TABLE IF NOT EXISTS card_failures (
  fingerprint  char(64) NOT NULL,
  failed_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_card_failures ON card_failures (fingerprint, failed_at DESC);

RESET ROLE;
