-- Publication logique des tables outbox pour Debezium (pgoutput).
-- Exige wal_level=logical (voir docker-compose, commande postgres).
-- Exécuté en superutilisateur après les scripts 01 à 03.
-- Le connecteur data/kafka/connect/connectors/postgres-outbox.json l'utilise par son nom
-- (publication.name=watchstore_outbox, publication.autocreate.mode=disabled) avec le slot watchstore_outbox_slot,
-- créé par Debezium lui-même à son premier démarrage (profil stream).
-- Une nouvelle table outbox doit être ajoutée ici (ALTER PUBLICATION ... ADD TABLE sur une base existante)
-- et dans table.include.list du connecteur.
CREATE PUBLICATION watchstore_outbox FOR TABLE orders.outbox, inventory.outbox, payments.outbox;
