-- =====================================================================
-- Migration 2026-10-29 : maintenance planifiée sur une base DÉJÀ initialisée.
-- Les fichiers de sql/ ne tournent qu'à la création de la base (volume vide) : ce fichier reprend
-- sql/10_maintenance.sql (fonctions appelées par le cron) et ajoute la lecture des séquences par
-- backup_ro (pg_dump en a besoin : make backup-check), déjà prévue par 00_roles_and_schemas.sh
-- pour une base neuve. Idempotent : peut être rejoué sans erreur.
-- Produit : orders.create_future_partitions(int), orders/inventory/payments.purge_outbox(interval)
-- (appelées par data/databases/postgres/sql/cron/*.sql, jobs pg-partitions et pg-outbox-purge de data/cron/ofelia.ini)
-- et SELECT sur les séquences des schémas orders, inventory, payments, auth pour backup_ro.
--
-- Application (depuis la racine, en superutilisateur) :
--   docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--     < data/databases/postgres/migrations/2026-10-29_maintenance.sql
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

-- ---------------------------------------------------------------- lecture des séquences par backup_ro
-- pg_dump lit la valeur courante de chaque séquence (order_ref_seq, colonnes IDENTITY) : sans SELECT
-- sur les séquences, la sauvegarde échoue (« permission denied for sequence »).
DO $$
DECLARE s text;
BEGIN
  FOREACH s IN ARRAY ARRAY['orders', 'inventory', 'payments', 'auth'] LOOP
    IF to_regnamespace(s) IS NOT NULL THEN
      EXECUTE format('GRANT SELECT ON ALL SEQUENCES IN SCHEMA %I TO backup_ro', s);
      EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I GRANT SELECT ON SEQUENCES TO backup_ro', 'svc_' || s, s);
    END IF;
  END LOOP;
END $$;
