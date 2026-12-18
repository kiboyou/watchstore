-- Rôle livreur (courier) sur une base existante : contrainte de la table auth.roles élargie puis rôle inséré.
-- Même contenu que sql/04_auth.sql pour une base neuve. Idempotent. Lancement (superutilisateur) :
--   docker compose exec -T postgres psql -U postgres -d watchstore < data/databases/postgres/migrations/2026-12-05_auth_courier.sql
SET ROLE svc_auth;
SET search_path = auth;
ALTER TABLE roles DROP CONSTRAINT IF EXISTS roles_name_check;
ALTER TABLE roles ADD CONSTRAINT roles_name_check
  CHECK (name IN ('admin','catalog_manager','analyst','logistics','courier','service_account'));
INSERT INTO roles (name, description) VALUES ('courier', 'Livreur : ses livraisons, validation par le code du client')
  ON CONFLICT (name) DO NOTHING;
UPDATE roles SET description = 'Logistique : lecture commandes, écriture stocks et entrepôts, livreurs et tournées'
  WHERE name = 'logistics';
RESET ROLE;
