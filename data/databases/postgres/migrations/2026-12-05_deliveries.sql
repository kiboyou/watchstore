-- =====================================================================
-- Livraisons (service Commandes, schéma orders) : adresse de livraison, livreurs et tournées.
-- MIGRATION d'une base existante (copie de sql/13_deliveries.sql). Lancement (superutilisateur) :
--   docker compose exec -T postgres psql -U postgres -d watchstore < data/databases/postgres/migrations/2026-12-05_deliveries.sql
-- - orders.ship_* : adresse saisie au paiement (boutique), lue par le livreur ; NULL pour les anciennes commandes.
-- - couriers : profil d'un livreur ; courier_id = user_id de son compte Auth (rôle courier, JWT sub).
-- - deliveries : une livraison = une commande confiée à un livreur. La logistique l'attribue (commande -> shipped),
--   le livreur la valide avec le code à 4 chiffres donné par le client (commande -> delivered) ou la déclare en échec
--   (absent, adresse introuvable...) : la logistique la réattribue alors (nouvelle livraison, nouveau code).
--   Code faux 5 fois : livraison verrouillée (locked), à réattribuer. Une seule livraison en cours par commande.
-- Utilisé par services/orders-service (app/repositories/delivery_repository.py). Lu par backup_ro.
-- =====================================================================
SET ROLE svc_orders;
SET search_path = orders;

ALTER TABLE orders ADD COLUMN IF NOT EXISTS ship_address     text;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS ship_postal_code text;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS ship_city        text;

CREATE TABLE IF NOT EXISTS couriers (
  courier_id  uuid PRIMARY KEY,                       -- user_id du compte Auth (rôle courier)
  name        text NOT NULL,
  phone       text,
  zone        text,                                   -- secteur indicatif (ex. Paris Est), affiché à la logistique
  active      boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS deliveries (
  delivery_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id       uuid NOT NULL,                       -- pas de clé étrangère : orders est partitionnée (clé avec created_at)
  order_ref      text NOT NULL,
  courier_id     uuid NOT NULL REFERENCES couriers,
  status         text NOT NULL DEFAULT 'assigned' CHECK (status IN ('assigned', 'delivered', 'failed', 'locked')),
  code           char(4) NOT NULL CHECK (code ~ '^[0-9]{4}$'),   -- montré au client seul (boutique), jamais au livreur
  attempts       smallint NOT NULL DEFAULT 0,         -- codes faux saisis
  assigned_by    text NOT NULL,
  assigned_at    timestamptz NOT NULL DEFAULT now(),
  closed_at      timestamptz,                         -- livrée, échec ou verrouillée
  recipient_name text,
  note           text
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_deliveries_open ON deliveries (order_id) WHERE status = 'assigned';
CREATE INDEX IF NOT EXISTS idx_deliveries_courier ON deliveries (courier_id, status, assigned_at DESC);
CREATE INDEX IF NOT EXISTS idx_deliveries_order ON deliveries (order_id, assigned_at DESC);

RESET ROLE;
