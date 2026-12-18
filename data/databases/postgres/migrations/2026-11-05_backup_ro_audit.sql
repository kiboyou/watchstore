-- =====================================================================
-- Migration 2026-11-05 : lecture de la séquence audit.events_id_seq par backup_ro
-- Rejouable sans risque (GRANT idempotent). Même droit que sql/09_audit.sql pour une base neuve.
-- Application : docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--               < data/databases/postgres/migrations/2026-11-05_backup_ro_audit.sql
-- Effet : tools/backup/backup_restore.sh (make backup-check, rôle backup_ro) sauvegarde maintenant le schéma audit ;
-- sans ce droit, pg_dump échoue sur « permission denied for sequence events_id_seq ».
-- =====================================================================
GRANT SELECT ON SEQUENCE audit.events_id_seq TO backup_ro;
