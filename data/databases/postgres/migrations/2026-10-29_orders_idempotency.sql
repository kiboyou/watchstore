-- =====================================================================
-- Migration 2026-10-29 : idempotence de POST /v1/orders (schéma orders)
-- Rejouable sans risque (IF NOT EXISTS). Même contenu que 01_orders.sql pour une base neuve.
--   response_body : corps de la première réponse, renvoyé tel quel (avec son code) lors d'un rejeu ;
--                   NULL = traitement en cours.
--   idx_idem_order : la Saga met à jour la réponse par order_id à chaque fin de Saga.
-- Lu et écrit par services/orders-service (repository.py, table orders.idempotency_keys, rôle svc_orders).
-- Effet sur les données : fige response_body des clés existantes (commandes déjà finalisées uniquement).
-- Application : docker compose exec -T postgres psql -U <superutilisateur> -d <base> -v ON_ERROR_STOP=1 \
--               < data/databases/postgres/migrations/2026-10-29_orders_idempotency.sql
-- =====================================================================
SET ROLE svc_orders;
SET search_path = orders;

ALTER TABLE idempotency_keys ADD COLUMN IF NOT EXISTS response_body jsonb;
CREATE INDEX IF NOT EXISTS idx_idem_order ON idempotency_keys (order_id);

-- Les clés créées avant la migration n'ont pas de corps : on fige la réponse des commandes déjà finalisées
-- (même code qu'avant ; corps = la commande dans son état actuel, même forme que repository.load_order).
-- Les commandes encore pending gardent response_body NULL : la réconciliation le remplira en les finalisant.
UPDATE idempotency_keys k
   SET response_body = to_jsonb(o) || jsonb_build_object(
         'lines', (SELECT COALESCE(jsonb_agg(jsonb_build_object('product_id', l.product_id, 'product_name', l.product_name,
                                                                'unit_price_cents', l.unit_price_cents, 'quantity', l.quantity,
                                                                'line_total_cents', l.line_total_cents) ORDER BY l.line_id), '[]'::jsonb)
                     FROM order_lines l WHERE l.order_id = o.order_id),
         'history', (SELECT COALESCE(jsonb_agg(jsonb_build_object('from_status', h.from_status, 'to_status', h.to_status,
                                                                  'reason', h.reason, 'changed_at', h.changed_at) ORDER BY h.changed_at, h.id), '[]'::jsonb)
                       FROM order_status_history h WHERE h.order_id = o.order_id))
  FROM orders o
 WHERE o.order_id = k.order_id AND k.response_body IS NULL AND o.status <> 'pending'
   AND k.response_code IN (200, 201, 402);
-- Anciennes réponses d'erreur (409 stock insuffisant, 503 dépendance indisponible) : corps d'erreur générique
UPDATE idempotency_keys k
   SET response_body = jsonb_build_object('code', CASE k.response_code WHEN 409 THEN 'INSUFFICIENT_STOCK' ELSE 'DEPENDENCY_UNAVAILABLE' END,
                                          'message', 'Réponse antérieure à la migration', 'trace_id', 'none')
  FROM orders o
 WHERE o.order_id = k.order_id AND k.response_body IS NULL AND o.status <> 'pending'
   AND k.response_code NOT IN (200, 201, 202, 402);

RESET ROLE;
