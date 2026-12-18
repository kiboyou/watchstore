-- Job cron pg-partitions (data/cron/ofelia.ini) : partitions mensuelles de orders et order_lines,
-- mois courant + 3 mois d'avance. Fonction définie dans sql/10_maintenance.sql.
-- Ce dossier n'est PAS exécuté à l'initialisation (seuls les fichiers /sql/[0-9]*.sql le sont).
-- Lancé chaque jour à 00:10 dans le conteneur postgres : psql -v ON_ERROR_STOP=1 -f /sql/cron/create_partitions.sql
-- Sortie : une ligne par partition (partition_name, result : créée, existe déjà ou bloquée par la partition DEFAULT).
SELECT * FROM orders.create_future_partitions(3);
