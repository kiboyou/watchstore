-- =====================================================================
-- Maintenance planifiée de la base (ADR-004, ADR-018), appelée par le cron
-- (data/cron/ofelia.ini, jobs pg-partitions et pg-outbox-purge, SQL dans sql/cron/).
--   orders.create_future_partitions(n)  partitions mensuelles des n mois suivants
--   <schéma>.purge_outbox(rétention)     lignes outbox déjà publiées par Debezium
-- Chaque fonction appartient au rôle du schéma (svc_<nom>) et s'exécute avec ses droits
-- (SECURITY DEFINER) : les partitions créées lui appartiennent, comme celles de l'init, et
-- héritent des droits par défaut (lecture pour backup_ro). EXECUTE retiré à PUBLIC : seul le
-- superutilisateur (cron) les appelle.
-- Idempotent (CREATE OR REPLACE) : même contenu que migrations/2026-10-29_maintenance.sql,
-- à appliquer sur une base déjà initialisée.
-- Exécuté en dernier par init/00_roles_and_schemas.sh (volume vide). Appelé ensuite chaque nuit par
-- sql/cron/create_partitions.sql (00:10) et sql/cron/purge_outbox.sql (04:30).
-- =====================================================================

-- ---------------------------------------------------------------- orders : partitions mensuelles
SET ROLE svc_orders;

-- Crée orders_AAAA_MM et order_lines_AAAA_MM du mois courant jusqu'à p_months_ahead mois plus tard.
-- Une partition déjà présente est laissée telle quelle. Si la partition DEFAULT contient déjà des lignes
-- du mois, PostgreSQL refuserait la création : le mois est signalé (WARNING) et sauté, sans rien déplacer
-- (un déplacement supprimerait les lignes de commande en cascade).
CREATE OR REPLACE FUNCTION orders.create_future_partitions(p_months_ahead int DEFAULT 3)
RETURNS TABLE (partition_name text, result text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = orders, pg_temp AS $$
DECLARE
  m      date := date_trunc('month', now())::date;
  last_m date := (date_trunc('month', now()) + make_interval(months => p_months_ahead))::date;
  parent text;
  col    text;
  n      bigint;
BEGIN
  WHILE m <= last_m LOOP
    FOREACH parent IN ARRAY ARRAY['orders', 'order_lines'] LOOP
      partition_name := parent || '_' || to_char(m, 'YYYY_MM');
      col := CASE parent WHEN 'orders' THEN 'created_at' ELSE 'order_created_at' END;
      IF to_regclass(format('orders.%I', partition_name)) IS NOT NULL THEN
        result := 'existe déjà';
      ELSE
        EXECUTE format('SELECT count(*) FROM orders.%I WHERE %I >= %L AND %I < %L',
                       parent || '_default', col, m, col, (m + interval '1 month')::date) INTO n;
        IF n > 0 THEN
          RAISE WARNING '% : % ligne(s) du mois dans %_default, partition non créée', partition_name, n, parent;
          result := 'bloquée par la partition DEFAULT';
        ELSE
          EXECUTE format('CREATE TABLE orders.%I PARTITION OF orders.%I FOR VALUES FROM (%L) TO (%L)',
                         partition_name, parent, m, (m + interval '1 month')::date);
          result := 'créée';
        END IF;
      END IF;
      RETURN NEXT;
    END LOOP;
    m := (m + interval '1 month')::date;
  END LOOP;
END $$;
REVOKE ALL ON FUNCTION orders.create_future_partitions(int) FROM PUBLIC;

-- ---------------------------------------------------------------- purge des tables outbox
-- Debezium lit l'INSERT dans le WAL (le WAL fait foi) : supprimer la ligne ensuite ne perd pas l'événement,
-- et le routeur d'événements outbox ignore les suppressions. On garde p_keep (7 jours) pour le diagnostic.
-- Tant que le slot de réplication de Debezium n'existe pas (profil stream jamais lancé), rien n'est purgé :
-- le premier démarrage du connecteur publie les lignes existantes (instantané initial).
CREATE OR REPLACE FUNCTION orders.purge_outbox(p_keep interval DEFAULT '7 days')
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = orders, pg_temp AS $$
DECLARE n bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_replication_slots WHERE slot_name = 'watchstore_outbox_slot') THEN
    RAISE NOTICE 'orders.outbox : slot watchstore_outbox_slot absent (Debezium jamais démarré), purge sautée';
    RETURN 0;
  END IF;
  DELETE FROM orders.outbox WHERE created_at < now() - p_keep;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;
REVOKE ALL ON FUNCTION orders.purge_outbox(interval) FROM PUBLIC;
RESET ROLE;

SET ROLE svc_inventory;
CREATE OR REPLACE FUNCTION inventory.purge_outbox(p_keep interval DEFAULT '7 days')
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = inventory, pg_temp AS $$
DECLARE n bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_replication_slots WHERE slot_name = 'watchstore_outbox_slot') THEN
    RAISE NOTICE 'inventory.outbox : slot watchstore_outbox_slot absent (Debezium jamais démarré), purge sautée';
    RETURN 0;
  END IF;
  DELETE FROM inventory.outbox WHERE created_at < now() - p_keep;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;
REVOKE ALL ON FUNCTION inventory.purge_outbox(interval) FROM PUBLIC;
RESET ROLE;

SET ROLE svc_payments;
CREATE OR REPLACE FUNCTION payments.purge_outbox(p_keep interval DEFAULT '7 days')
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = payments, pg_temp AS $$
DECLARE n bigint;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_replication_slots WHERE slot_name = 'watchstore_outbox_slot') THEN
    RAISE NOTICE 'payments.outbox : slot watchstore_outbox_slot absent (Debezium jamais démarré), purge sautée';
    RETURN 0;
  END IF;
  DELETE FROM payments.outbox WHERE created_at < now() - p_keep;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;
REVOKE ALL ON FUNCTION payments.purge_outbox(interval) FROM PUBLIC;
RESET ROLE;
