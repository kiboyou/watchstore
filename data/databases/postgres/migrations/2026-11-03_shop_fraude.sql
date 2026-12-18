-- =====================================================================
-- Migration 2026-11-03 : boutique en ligne et détection de fraude par client
-- Rejouable sans risque (IF NOT EXISTS). Même contenu que 03_payments.sql, 05_analytics.sql et 11_shop.sql
-- pour une base neuve. Prérequis : make db-add-schema NAME=shop (schéma shop et rôle svc_shop).
-- Application : docker compose exec -T postgres psql -U <superutilisateur> -d <base> -v ON_ERROR_STOP=1 \
--               < data/databases/postgres/migrations/2026-11-03_shop_fraude.sql
-- Effets : payments.payments (customer_id, card_fingerprint, provider, provider_ref, idx_payments_customer) ;
-- analytics.alerts (contrainte alerts_alert_type_check recréée avec les quatre fraud_*, idx_alerts_subject) ;
-- shop.accounts et shop.sessions. Chaque bloc s'exécute sous le rôle propriétaire (SET ROLE), d'où le superutilisateur.
-- À appliquer AVANT de démarrer la nouvelle version de payments (INSERT des nouvelles colonnes), de FraudDetectionJob
-- (sinon le CHECK rejette les alertes fraud_*) et de shop. make db-add-schema ne donne pas à backup_ro la lecture
-- du schéma shop (à accorder à la main si besoin).
-- =====================================================================

-- Paiements : ce que la détection de fraude (job temps réel) lit dans l'événement, et le prestataire utilisé.
--   customer_id      : client payeur (clé des règles « par client »)
--   card_fingerprint : empreinte de la carte (SHA-256 calculé dans le navigateur, ou empreinte Stripe) ;
--                      permet de compter les cartes différentes sans jamais stocker le numéro
--   provider / provider_ref : « simulation » ou « stripe » et l'identifiant du PaymentIntent
SET ROLE svc_payments;
SET search_path = payments;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS customer_id uuid;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS card_fingerprint text;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS provider text NOT NULL DEFAULT 'simulation';
ALTER TABLE payments ADD COLUMN IF NOT EXISTS provider_ref text;
CREATE INDEX IF NOT EXISTS idx_payments_customer ON payments (customer_id, created_at);
RESET ROLE;

-- Alertes : les quatre règles de fraude du job temps réel de fraude (data/spark-streaming/jobs/fraud_detection.py)
SET ROLE svc_analytics;
SET search_path = analytics;
ALTER TABLE alerts DROP CONSTRAINT IF EXISTS alerts_alert_type_check;
ALTER TABLE alerts ADD CONSTRAINT alerts_alert_type_check CHECK (alert_type IN
  ('low_stock','payment_failure_spike','order_peak','abandoned_cart','warehouse_saturation',
   'fraud_repeated_refusals','fraud_multiple_cards','fraud_abnormal_amount','fraud_order_burst'));
CREATE INDEX IF NOT EXISTS idx_alerts_subject ON alerts (subject_id, detected_at DESC);
RESET ROLE;

-- Boutique : comptes clients facultatifs et sessions (même contenu que sql/11_shop.sql)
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

RESET ROLE;
