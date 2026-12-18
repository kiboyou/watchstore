-- =====================================================================
-- Service Paiement : schéma payments
-- Règle de démo : refus automatique au-dessus de PAYMENT_LIMIT_CENTS (.env).
-- Le sujet propose 200 € ; pour des montres, la valeur est rendue configurable
-- (voir dossier technique, section Saga).
-- Exécuté une fois par init/00_roles_and_schemas.sh (volume vide), sous le rôle svc_payments.
-- Produit : type payment_status, tables payments (un encaissement par idem_key, jamais de numéro de carte
-- complet, motif obligatoire si refus ; client payeur, empreinte de carte, prestataire simulation | stripe et
-- référence du PaymentIntent) et outbox.
-- Utilisé par services/payment-service (svc_payments) ; outbox lue par Debezium vers watchstore.payments.v1, dont
-- FraudDetectionJob (streaming) lit customer_id et card_fingerprint. Base existante : colonnes et index ajoutés par
-- migrations/2026-11-03_shop_fraude.sql.
-- =====================================================================
SET ROLE svc_payments;
SET search_path = payments;

CREATE TYPE payment_status AS ENUM ('authorized', 'captured', 'refused', 'refunded');

CREATE TABLE payments (
  payment_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id       uuid NOT NULL,                        -- lien vers orders (vérifié par le code)
  idem_key       text NOT NULL UNIQUE,                 -- un seul encaissement par commande
  amount_cents   bigint NOT NULL CHECK (amount_cents > 0),
  currency       char(3) NOT NULL DEFAULT 'EUR',
  method         text NOT NULL CHECK (method IN ('card', 'paypal', 'transfer')),
  status         payment_status NOT NULL,
  refusal_reason text,
  card_last4     char(4),                              -- jamais le numéro complet
  customer_id    uuid,                                 -- client payeur (règles de fraude par client)
  card_fingerprint text,                               -- empreinte de la carte, jamais le numéro
  provider       text NOT NULL DEFAULT 'simulation',   -- simulation | stripe
  provider_ref   text,                                 -- identifiant du PaymentIntent Stripe
  created_at     timestamptz NOT NULL DEFAULT now(),
  CHECK (status <> 'refused' OR refusal_reason IS NOT NULL)
);

-- Outbox transactionnelle lue par Debezium (Kafka Connect, outbox event router, ADR-018).
-- L'événement part vers Kafka seulement si la transaction métier est validée.
-- Les lignes sont purgées par un job cron après publication (le WAL fait foi).
CREATE TABLE outbox (
  event_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  aggregate_type text NOT NULL DEFAULT 'payments',   -- sert au routage : watchstore.<aggregate_type>.v1
  aggregate_id   uuid NOT NULL,                         -- clé du message Kafka
  event_type     text NOT NULL,
  payload        jsonb NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now()
);
GRANT USAGE ON SCHEMA payments TO svc_cdc;
GRANT SELECT ON outbox TO svc_cdc;

CREATE INDEX idx_pay_order          ON payments (order_id);
CREATE INDEX idx_pay_status_created ON payments (status, created_at DESC);
CREATE INDEX idx_payments_customer ON payments (customer_id, created_at);
CREATE INDEX idx_outbox_created ON outbox (created_at);

RESET ROLE;
