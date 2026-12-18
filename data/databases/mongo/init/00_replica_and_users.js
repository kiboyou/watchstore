/*
 * data/databases/mongo/init/00_replica_and_users.js : premier script d'initialisation de MongoDB.
 * Exécuté par l'image mongo au premier démarrage seulement (volume mongodata vide), depuis
 * /docker-entrypoint-initdb.d (data/databases/mongo/init monté en lecture seule, data/databases/compose.yaml).
 * Entrées : MONGO_CATALOG_PWD, MONGO_CDC_PWD, MONGO_BACKUP_PWD (environnement du conteneur mongo, .env).
 * Effet : crée dans la base admin les utilisateurs
 *   svc_catalog : readWrite sur catalog (service Catalogue PHP, MONGO_URI) ;
 *   svc_cdc     : lecture de catalog, local, config + clusterMonitor (change stream lu par Debezium) ;
 *   backup      : rôle backup (mongodump de make backup-check, lecture du catalogue par le lake).
 * Le replica set à un nœud (rs0) est nécessaire pour les transactions et pour
 * le change stream lu par Debezium (ADR-018). rs.initiate est fait par le healthcheck.
 */
const catalogPwd = process.env.MONGO_CATALOG_PWD;
const cdcPwd = process.env.MONGO_CDC_PWD;
db = db.getSiblingDB("admin");
db.createUser({ user: "svc_catalog", pwd: catalogPwd, roles: [{ role: "readWrite", db: "catalog" }] });
db.createUser({ user: "svc_cdc", pwd: cdcPwd, roles: [{ role: "read", db: "catalog" }, { role: "read", db: "local" }, { role: "read", db: "config" }, { role: "clusterMonitor", db: "admin" }] });
db.createUser({ user: "backup", pwd: process.env.MONGO_BACKUP_PWD, roles: [{ role: "backup", db: "admin" }] });
