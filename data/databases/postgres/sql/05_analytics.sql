-- =====================================================================
-- Schéma analytics : couche de service des résultats temps réel Spark Structured Streaming
-- Écrit par les jobs PySpark (data/spark-streaming/jobs, foreachBatch + JDBC en upsert idempotent),
-- lu par l'API dashboard (data/dashboard-api).
-- La clé naturelle (window_start, metric) rend la réécriture d'une fenêtre
-- rejouée après une reprise sans effet : c'est la base de l'exactly-once de
-- bout en bout (ADR-009).
-- Exécuté une fois par init/00_roles_and_schemas.sh (volume vide), sous le rôle svc_analytics.
-- Produit : tables kpi_windows, alerts (dont les quatre types fraud_* du job fraud_detection, sujet = customer_id,
-- et l'index idx_alerts_subject utilisé par GET /v1/fraud/customers/{id} du Dashboard), warehouse_fill.
-- Écrit par Spark Streaming et lu par le Dashboard avec le rôle svc_analytics ; lu aussi par Grafana et le générateur de
-- trafic avec backup_ro (lecture seule). Base existante : migrations/2026-11-03_shop_fraude.sql.
-- =====================================================================
SET ROLE svc_analytics;
SET search_path = analytics;

-- Métriques écrites par le job kpi_realtime : orders_count, revenue_cents, payment_failures (fenêtre fixe d'1 min)
-- et stockout_rate (instantané à la fin de chaque minute où le stock a bougé, entre 0 et 1).
-- avg_basket_cents est autorisée mais JAMAIS écrite : l'API calcule le panier moyen (CA / commandes).
CREATE TABLE kpi_windows (
  window_start timestamptz NOT NULL,
  window_end   timestamptz NOT NULL,
  metric       text NOT NULL CHECK (metric IN ('orders_count','revenue_cents','avg_basket_cents','stockout_rate','payment_failures')),
  value        numeric NOT NULL,
  batch_id     bigint NOT NULL,                  -- numéro du micro-lot Spark qui a écrit la ligne (dernière écriture)
  computed_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (window_start, metric)
);

CREATE TABLE alerts (
  alert_id     text PRIMARY KEY,                 -- hash déterministe (type + clé + fenêtre) => pas de doublon
  alert_type   text NOT NULL CHECK (alert_type IN ('low_stock','payment_failure_spike','order_peak','abandoned_cart','warehouse_saturation',
                 'fraud_repeated_refusals','fraud_multiple_cards','fraud_abnormal_amount','fraud_order_burst')),
  severity     text NOT NULL CHECK (severity IN ('info','warning','critical')),
  subject_id   text NOT NULL,                    -- product_id, warehouse_id, session_id, ou « payments » / « orders » (alertes globales)
  message      text NOT NULL,
  event_time   timestamptz NOT NULL,
  detected_at  timestamptz NOT NULL DEFAULT now(),
  acknowledged boolean NOT NULL DEFAULT false
);

CREATE INDEX idx_alerts_subject ON alerts (subject_id, detected_at DESC);

CREATE TABLE warehouse_fill (
  warehouse_id text NOT NULL,
  window_start timestamptz NOT NULL,
  units        int NOT NULL,
  capacity     int NOT NULL,
  fill_pct     numeric(5,2) NOT NULL,
  status       text NOT NULL CHECK (status IN ('normal','saturation_proche')),
  PRIMARY KEY (warehouse_id, window_start)
);

CREATE INDEX idx_alerts_recent ON alerts (detected_at DESC);
CREATE INDEX idx_kpi_metric    ON kpi_windows (metric, window_start DESC);

RESET ROLE;
