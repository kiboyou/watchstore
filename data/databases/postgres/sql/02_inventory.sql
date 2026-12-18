-- =====================================================================
-- Service Stock : schéma inventory
-- Exécuté une fois par init/00_roles_and_schemas.sh (volume vide), sous le rôle svc_inventory.
-- Produit : types warehouse_kind, reservation_status, movement_reason ; tables warehouses, stock_levels
-- (verrou optimiste version, reserved <= on_hand), reservations (expiration 15 min), reservation_lines,
-- stock_movements, outbox (clé Kafka = warehouse_id) ; vue stock_available (avec version) ; fonction reserve_line().
-- Utilisé par services/stock-service (svc_inventory) ; outbox lue par Debezium vers watchstore.inventory.v1.
-- Données de référence (entrepôts, stock initial) : 07_seed_reference.sql.
-- =====================================================================
SET ROLE svc_inventory;
SET search_path = inventory;

CREATE TYPE warehouse_kind     AS ENUM ('main', 'boutique', 'secure_vault');
CREATE TYPE reservation_status AS ENUM ('active', 'confirmed', 'released', 'expired');
CREATE TYPE movement_reason    AS ENUM ('reception', 'reservation', 'release', 'shipment', 'return', 'adjustment');

CREATE TABLE warehouses (
  warehouse_id   text PRIMARY KEY CHECK (warehouse_id ~ '^WH-[A-Z]{3}$'),   -- ex. WH-REI
  name           text NOT NULL,
  city           text NOT NULL,
  kind           warehouse_kind NOT NULL DEFAULT 'main',
  capacity_units int  NOT NULL CHECK (capacity_units > 0),
  alert_threshold_pct numeric(5,2) NOT NULL DEFAULT 90.00 CHECK (alert_threshold_pct BETWEEN 1 AND 100),
  created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE stock_levels (
  product_id        text NOT NULL,                                 -- lien vers le catalogue
  warehouse_id      text NOT NULL REFERENCES warehouses(warehouse_id),
  on_hand           int  NOT NULL DEFAULT 0 CHECK (on_hand >= 0),
  reserved          int  NOT NULL DEFAULT 0 CHECK (reserved >= 0),
  reorder_threshold int  NOT NULL DEFAULT 2 CHECK (reorder_threshold >= 0),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  version           int  NOT NULL DEFAULT 0,                       -- verrou optimiste
  PRIMARY KEY (product_id, warehouse_id),
  CHECK (reserved <= on_hand)                                      -- on ne réserve jamais plus que le stock
);

-- Lue par GET /v1/inventory/{id} et /low-stock : colonnes du schéma StockLevel du contrat (version comprise).
-- Base existante : migrations/2026-11-05_inventory_stock_version.sql.
CREATE VIEW stock_available AS
  SELECT product_id, warehouse_id, on_hand, reserved, (on_hand - reserved) AS available, reorder_threshold, version
  FROM stock_levels;

CREATE TABLE reservations (
  reservation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id       uuid NOT NULL,                     -- lien vers orders (vérifié par le code)
  idem_key       text NOT NULL UNIQUE,              -- même demande = une seule réservation
  status         reservation_status NOT NULL DEFAULT 'active',
  created_at     timestamptz NOT NULL DEFAULT now(),
  expires_at     timestamptz NOT NULL DEFAULT now() + interval '15 minutes'
);

CREATE TABLE reservation_lines (
  reservation_id uuid NOT NULL REFERENCES reservations(reservation_id) ON DELETE CASCADE,
  product_id     text NOT NULL,
  warehouse_id   text NOT NULL REFERENCES warehouses(warehouse_id),
  quantity       int  NOT NULL CHECK (quantity > 0),
  PRIMARY KEY (reservation_id, product_id, warehouse_id)
);

CREATE TABLE stock_movements (
  movement_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  product_id   text NOT NULL,
  warehouse_id text NOT NULL REFERENCES warehouses(warehouse_id),
  delta        int  NOT NULL CHECK (delta <> 0),
  reason       movement_reason NOT NULL,
  ref_id       text,                                  -- order_id, n° de bon de réception...
  created_at   timestamptz NOT NULL DEFAULT now()
);

-- Outbox transactionnelle lue par Debezium (Kafka Connect, outbox event router, ADR-018).
-- L'événement part vers Kafka seulement si la transaction métier est validée.
-- Les lignes sont purgées par un job cron après publication (le WAL fait foi).
CREATE TABLE outbox (
  event_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  aggregate_type text NOT NULL DEFAULT 'inventory',   -- sert au routage : watchstore.<aggregate_type>.v1
  aggregate_id   text NOT NULL,                         -- clé du message Kafka (warehouse_id)
  event_type     text NOT NULL,
  payload        jsonb NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now()
);
GRANT USAGE ON SCHEMA inventory TO svc_cdc;
GRANT SELECT ON outbox TO svc_cdc;

CREATE INDEX idx_stock_low        ON stock_levels (warehouse_id) WHERE on_hand - reserved <= reorder_threshold;
CREATE INDEX idx_resa_order       ON reservations (order_id);
CREATE INDEX idx_resa_expiring    ON reservations (expires_at) WHERE status = 'active';
CREATE INDEX idx_mov_wh_created   ON stock_movements (warehouse_id, created_at DESC);
CREATE INDEX idx_outbox_created ON outbox (created_at);

-- Réservation atomique : toutes les lignes ou aucune.
-- Appelée dans une transaction par POST /v1/reservations.
CREATE OR REPLACE FUNCTION reserve_line(p_product text, p_wh text, p_qty int) RETURNS void AS $$
BEGIN
  UPDATE stock_levels
     SET reserved = reserved + p_qty, updated_at = now(), version = version + 1
   WHERE product_id = p_product AND warehouse_id = p_wh
     AND on_hand - reserved >= p_qty;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'INSUFFICIENT_STOCK %/%', p_product, p_wh USING ERRCODE = 'P0001';
  END IF;
END $$ LANGUAGE plpgsql;

RESET ROLE;
