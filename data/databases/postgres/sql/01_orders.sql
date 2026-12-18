-- =====================================================================
-- Service Commandes : schéma orders
-- product_id (catalogue) et reservation_id (stock) sont des liens
-- vérifiés par le code, sans clé étrangère entre services.
-- Exécuté une fois par init/00_roles_and_schemas.sh (volume vide), sous le rôle svc_orders (SET ROLE) :
-- tous les objets appartiennent au rôle du service.
-- Produit : type order_status, tables customers, orders et order_lines (partitionnées par mois, partitions
-- de -12 à +3 mois et DEFAULT), order_status_history, idempotency_keys, outbox ; séquence order_ref_seq.
-- Utilisé par services/orders-service (svc_orders, Saga) ; outbox lue par Debezium (svc_cdc, 08_publication_cdc.sql)
-- et routée vers watchstore.orders.v1 (et watchstore.shipments.v1 selon aggregate_type).
-- =====================================================================
SET ROLE svc_orders;
SET search_path = orders;

-- pgcrypto est créée par init/00_roles_and_schemas.sh

CREATE TYPE order_status AS ENUM
  ('pending', 'paid', 'preparing', 'shipped', 'delivered', 'payment_failed', 'cancelled');

CREATE TABLE customers (
  customer_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email         text NOT NULL UNIQUE CHECK (email ~* '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
  first_name    text NOT NULL,
  last_name     text NOT NULL,
  phone         text,
  country_code  char(2) NOT NULL DEFAULT 'FR',
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE SEQUENCE order_ref_seq;

-- Table partitionnée par mois sur created_at (ADR-004).
-- La clé primaire doit contenir la clé de partition.
CREATE TABLE orders (
  order_id      uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at    timestamptz NOT NULL DEFAULT now(),
  order_ref     text NOT NULL DEFAULT ('WS-' || to_char(now(),'YYYY') || '-' || lpad(nextval('order_ref_seq')::text, 6, '0')),
  customer_id   uuid NOT NULL REFERENCES customers(customer_id),
  status        order_status NOT NULL DEFAULT 'pending',
  total_cents   bigint NOT NULL CHECK (total_cents >= 0),
  currency      char(3) NOT NULL DEFAULT 'EUR',
  reservation_id uuid,                 -- lien vers inventory.reservations (vérifié par le code)
  payment_id     uuid,                 -- lien vers payments.payments (vérifié par le code)
  updated_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (order_id, created_at)
) PARTITION BY RANGE (created_at);

CREATE TABLE order_lines (
  line_id          bigint GENERATED ALWAYS AS IDENTITY,
  order_id         uuid NOT NULL,
  order_created_at timestamptz NOT NULL,
  product_id       text NOT NULL,                       -- lien vers le catalogue MongoDB
  product_name     text NOT NULL,                       -- copie au moment de l'achat (le catalogue peut changer)
  unit_price_cents bigint NOT NULL CHECK (unit_price_cents > 0),
  quantity         int    NOT NULL CHECK (quantity BETWEEN 1 AND 10),
  line_total_cents bigint GENERATED ALWAYS AS (unit_price_cents * quantity) STORED,
  PRIMARY KEY (line_id, order_created_at),
  FOREIGN KEY (order_id, order_created_at) REFERENCES orders(order_id, created_at) ON DELETE CASCADE
) PARTITION BY RANGE (order_created_at);

-- Historique des statuts : alimente l'onglet Commandes et la traçabilité de la Saga
CREATE TABLE order_status_history (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id    uuid NOT NULL,
  from_status order_status,
  to_status   order_status NOT NULL,
  reason      text,
  changed_at  timestamptz NOT NULL DEFAULT now()
);

-- Idempotence : la même requête POST /v1/orders rejouée renvoie le même code et le même corps.
-- response_body NULL = traitement en cours (une requête concurrente reçoit 409 IDEMPOTENCY_IN_PROGRESS).
-- Migration pour une base existante : data/databases/postgres/migrations/2026-10-29_orders_idempotency.sql
CREATE TABLE idempotency_keys (
  idem_key      text PRIMARY KEY,
  request_hash  text NOT NULL,
  order_id      uuid NOT NULL,
  response_code int  NOT NULL,
  response_body jsonb,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- Outbox transactionnelle lue par Debezium (Kafka Connect, outbox event router, ADR-018).
-- L'événement part vers Kafka seulement si la transaction métier est validée.
-- Les lignes sont purgées par un job cron après publication (le WAL fait foi).
CREATE TABLE outbox (
  event_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  aggregate_type text NOT NULL DEFAULT 'orders',   -- sert au routage : watchstore.<aggregate_type>.v1
  aggregate_id   uuid NOT NULL,                         -- clé du message Kafka
  event_type     text NOT NULL,
  payload        jsonb NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now()
);
GRANT USAGE ON SCHEMA orders TO svc_cdc;
GRANT SELECT ON outbox TO svc_cdc;

-- Partitions mensuelles (un job cron crée les suivantes à l'avance)
DO $$
DECLARE m date := date_trunc('month', now())::date - interval '12 months';
BEGIN
  FOR i IN 0..15 LOOP
    EXECUTE format('CREATE TABLE IF NOT EXISTS orders_%s PARTITION OF orders FOR VALUES FROM (%L) TO (%L)',
                   to_char(m,'YYYY_MM'), m, (m + interval '1 month')::date);
    EXECUTE format('CREATE TABLE IF NOT EXISTS order_lines_%s PARTITION OF order_lines FOR VALUES FROM (%L) TO (%L)',
                   to_char(m,'YYYY_MM'), m, (m + interval '1 month')::date);
    m := (m + interval '1 month')::date;
  END LOOP;
END $$;
CREATE TABLE orders_default      PARTITION OF orders      DEFAULT;
CREATE TABLE order_lines_default PARTITION OF order_lines DEFAULT;

-- Index (comparés avec EXPLAIN, voir demo_explain.sql)
CREATE INDEX idx_orders_customer_created ON orders (customer_id, created_at DESC);
CREATE INDEX idx_orders_status_created   ON orders (status, created_at DESC);
CREATE UNIQUE INDEX uq_orders_ref        ON orders (order_ref, created_at);
CREATE INDEX idx_lines_order             ON order_lines (order_id, order_created_at);
CREATE INDEX idx_lines_product           ON order_lines (product_id);   -- "ce produit a-t-il été commandé ?"
CREATE INDEX idx_outbox_created ON outbox (created_at);
CREATE INDEX idx_status_hist_order       ON order_status_history (order_id, changed_at);
CREATE INDEX idx_idem_order              ON idempotency_keys (order_id);       -- réponse figée à chaque fin de Saga

RESET ROLE;
