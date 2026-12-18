/*
 * =====================================================================
 * data/databases/mongo/init/01_catalog_collection.js
 * Catalogue WatchStore : base "catalog", collection "products" (ADR-002).
 * Exécuté après 00_replica_and_users.js, au premier démarrage (docker-entrypoint-initdb.d).
 * Lancement à la main : mongosh "$MONGO_URI" 01_catalog_collection.js
 * Effet : collection products avec validateur $jsonSchema strict (product_id WS-NNNNNN, prix en
 * centimes, catégorie automatique / quartz / connectee / bracelet...), index uniques product_id et sku,
 * index texte pondéré en français, index de filtrage, compteur counters{_id: "product_id"}
 * incrémenté par le service Catalogue à chaque création (findOneAndUpdate).
 * Le validateur impose le tronc commun ; "attributes" reste souple
 * mais doit respecter le gabarit de sa catégorie (contracts/catalog/attribute_templates.json,
 * contrôle applicatif + validateur).
 * =====================================================================
 */
db = db.getSiblingDB("catalog");

db.createCollection("products", {
  validator: {
    $jsonSchema: {
      bsonType: "object",
      required: ["product_id", "sku", "name", "brand", "category", "price_cents", "currency",
                 "status", "launch_date", "attributes", "created_at", "updated_at"],
      properties: {
        product_id:  { bsonType: "string", pattern: "^WS-[0-9]{6}$", description: "attribué par l'application, unique" },
        sku:         { bsonType: "string" },
        name:        { bsonType: "string", minLength: 2, maxLength: 120 },
        brand:       { bsonType: "string" },
        collection_name: { bsonType: "string" },
        category:    { enum: ["automatique", "quartz", "connectee", "bracelet"] },
        gender:      { enum: ["homme", "femme", "mixte"] },
        price_cents: { bsonType: ["int", "long"], minimum: 1, description: "en centimes, comme PostgreSQL" },
        currency:    { enum: ["EUR"] },
        status:      { enum: ["active", "inactive"] },
        launch_date: { bsonType: "date", description: "sert à la règle Black Friday (ancien / nouveau)" },
        description: { bsonType: "string", maxLength: 4000 },
        images: {
          bsonType: "array",
          items: {
            bsonType: "object",
            required: ["object_key", "role"],
            properties: {
              object_key: { bsonType: "string", description: "clé dans le bucket MinIO watchstore-media" },
              role:       { enum: ["main", "dial", "side", "strap", "lifestyle"] },
              alt:        { bsonType: "string" }
            }
          }
        },
        attributes:  { bsonType: "object" },
        promotion: {
          bsonType: ["object", "null"],
          properties: {
            code: { bsonType: "string" }, percent: { bsonType: "int", minimum: 1, maximum: 90 },
            starts_at: { bsonType: "date" }, ends_at: { bsonType: "date" }
          }
        },
        tags:        { bsonType: "array", items: { bsonType: "string" } },
        version:     { bsonType: "int", description: "verrou optimiste pour les mises à jour" },
        created_at:  { bsonType: "date" },
        updated_at:  { bsonType: "date" },
        archived_at: { bsonType: ["date", "null"] }
      }
    }
  },
  validationLevel: "strict",
  validationAction: "error"
});

// Index
db.products.createIndex({ product_id: 1 }, { unique: true, name: "uq_product_id" });
db.products.createIndex({ sku: 1 },        { unique: true, name: "uq_sku" });
db.products.createIndex(
  { name: "text", description: "text", brand: "text" },
  { name: "txt_search", default_language: "french", weights: { name: 10, brand: 5, description: 1 } }
);
db.products.createIndex({ category: 1, status: 1, price_cents: 1 }, { name: "idx_cat_status_price" });
db.products.createIndex({ brand: 1, status: 1 },                    { name: "idx_brand_status" });
db.products.createIndex({ "attributes.diametre_mm": 1 },            { name: "idx_diametre", sparse: true });

// Compteur pour attribuer product_id de façon unique (findOneAndUpdate atomique)
db.counters.insertOne({ _id: "product_id", seq: 0 });

// Les utilisateurs (svc_catalog en lecture/écriture sur catalog, svc_cdc, backup) sont créés par 00_replica_and_users.js
