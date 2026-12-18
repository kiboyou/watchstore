-- =====================================================================
-- Migration 2026-11-05 : colonne version dans la vue inventory.stock_available
-- Rejouable sans risque (CREATE OR REPLACE VIEW). Même contenu que sql/02_inventory.sql pour une base neuve.
-- Application : docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--               < data/databases/postgres/migrations/2026-11-05_inventory_stock_version.sql
-- Effet : GET /v1/inventory/{product_id} et GET /v1/inventory/low-stock (services/stock-service, SELECT * sur la vue)
-- renvoient version, comme le décrit le schéma StockLevel de contracts/openapi/inventory.v1.yaml.
-- La colonne est ajoutée en dernière position (CREATE OR REPLACE VIEW ne peut qu'ajouter des colonnes à la fin) ;
-- les droits déjà accordés sur la vue sont conservés.
-- =====================================================================
SET ROLE svc_inventory;
SET search_path = inventory;
CREATE OR REPLACE VIEW stock_available AS
  SELECT product_id, warehouse_id, on_hand, reserved, (on_hand - reserved) AS available, reorder_threshold, version
  FROM stock_levels;
RESET ROLE;
