-- Job cron pg-outbox-purge (data/cron/ofelia.ini) : lignes outbox de plus de 7 jours, déjà publiées
-- par Debezium (lues dans le WAL). Fonctions définies dans sql/10_maintenance.sql.
-- Ce dossier n'est PAS exécuté à l'initialisation (seuls les fichiers /sql/[0-9]*.sql le sont).
-- Lancé chaque jour à 04:30 dans le conteneur postgres : psql -v ON_ERROR_STOP=1 -f /sql/cron/purge_outbox.sql
-- Sortie : nombre de lignes supprimées par schéma (0 tant que le slot de Debezium n'existe pas).
SELECT orders.purge_outbox()    AS orders_purgees,
       inventory.purge_outbox() AS inventory_purgees,
       payments.purge_outbox()  AS payments_purgees;
