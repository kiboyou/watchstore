-- =====================================================================
-- Démonstration EXPLAIN avant / après index (livrable volet 1)
-- Les temps réels sont à mesurer sur votre machine et à reporter
-- dans le dossier : ne jamais recopier de chiffres non mesurés.
-- Non numéroté : jamais exécuté à l'initialisation. Lancement à la main (monté sur /sql) :
--   docker compose exec postgres psql -U postgres -d watchstore -f /sql/demo_explain.sql
-- Attention : supprime puis recrée l'index idx_orders_customer_created de orders (verrou bref sur la table).
-- Plus parlant avec du volume : lancer make demo quelques minutes avant.
-- =====================================================================
SET ROLE svc_orders; SET search_path = orders;

-- Requête 1 : les commandes récentes d'un client (onglet Commandes, fiche client)
DROP INDEX IF EXISTS idx_orders_customer_created;
EXPLAIN (ANALYZE, BUFFERS)
SELECT order_ref, status, total_cents, created_at
FROM orders
WHERE customer_id = (SELECT customer_id FROM customers LIMIT 1)
  AND created_at >= now() - interval '90 days'
ORDER BY created_at DESC LIMIT 20;
-- Attendu : Seq Scan sur chaque partition des 90 derniers jours

CREATE INDEX idx_orders_customer_created ON orders (customer_id, created_at DESC);
ANALYZE orders;
EXPLAIN (ANALYZE, BUFFERS)
SELECT order_ref, status, total_cents, created_at
FROM orders
WHERE customer_id = (SELECT customer_id FROM customers LIMIT 1)
  AND created_at >= now() - interval '90 days'
ORDER BY created_at DESC LIMIT 20;
-- Attendu : Index Scan + élagage de partitions (partition pruning)

-- Requête 2 : élagage de partitions seul (sans index), filtre sur un mois
EXPLAIN SELECT count(*) FROM orders
WHERE created_at >= date_trunc('month', now()) AND created_at < date_trunc('month', now()) + interval '1 month';
-- Attendu : une seule partition parcourue

RESET ROLE;

-- Côté MongoDB (mongosh), même démarche :
-- db.products.find({$text:{$search:"automatique acier"}}).explain("executionStats")
-- avant index : COLLSCAN / après index texte : TEXT_MATCH + IXSCAN
