/*
 * data/databases/mongo/seed/after_import.js : exécuté par le conteneur seed-catalog (tools/compose.yaml)
 * juste après le mongoimport de 02_exemples_produits.json (34 montres WS-000001 à WS-000034, upsert).
 * Après l'import des exemples : le compteur product_id doit dépasser les identifiants déjà utilisés.
 * Effet : counters{_id: "product_id"}.seq porté à au moins 34 ($max, upsert) ; le prochain produit créé
 * par le service Catalogue reçoit donc WS-000035. Idempotent.
 * À mettre à jour si des produits sont ajoutés au fichier d'exemples.
 */
db = db.getSiblingDB("catalog");
db.counters.updateOne({ _id: "product_id" }, { $max: { seq: 34 } }, { upsert: true });
