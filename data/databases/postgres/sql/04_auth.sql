-- =====================================================================
-- Service Auth (bonus du sujet) : schéma auth
-- Utilisateurs internes WatchStore. Aucun lien avec les clients du site.
-- Exécuté une fois par init/00_roles_and_schemas.sh (volume vide), sous le rôle svc_auth.
-- Produit : tables users (mot de passe bcrypt), roles (5 rôles insérés ici), user_roles, service_clients
-- (comptes techniques, clé d'API hachée), refresh_tokens, access_denials (journal des 401/403).
-- Utilisé par services/auth-service (svc_auth). Les comptes de démonstration et les comptes techniques sont créés
-- ensuite par le conteneur seed-auth (python -m app.seed, tools/compose.yaml), pas par ce script.
-- =====================================================================
SET ROLE svc_auth;
SET search_path = auth;

CREATE TABLE users (
  user_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email         text NOT NULL UNIQUE,
  display_name  text NOT NULL,
  password_hash text NOT NULL CHECK (password_hash ~ '^\$2[aby]\$'),   -- bcrypt (PHP produit $2y$, Python $2b$)
  is_active     boolean NOT NULL DEFAULT true,
  created_at    timestamptz NOT NULL DEFAULT now(),
  last_login_at timestamptz
);

CREATE TABLE roles (
  role_id     smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name        text NOT NULL UNIQUE
              CHECK (name IN ('admin','catalog_manager','analyst','logistics','courier','service_account')),
  description text NOT NULL
);

CREATE TABLE user_roles (
  user_id    uuid     NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  role_id    smallint NOT NULL REFERENCES roles(role_id),
  granted_by uuid     REFERENCES users(user_id),
  granted_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, role_id)
);

-- Comptes techniques (service_account) : clé d'API hachée, rôle limité
CREATE TABLE service_clients (
  client_id    text PRIMARY KEY,                      -- ex. svc-orders
  api_key_hash text NOT NULL,
  allowed_scopes text[] NOT NULL,                     -- ex. {inventory:reserve, payments:charge}
  is_active    boolean NOT NULL DEFAULT true,
  created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE refresh_tokens (
  token_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id    uuid NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  token_hash text NOT NULL UNIQUE,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz
);

-- Journal des refus 401/403 (utile en soutenance)
CREATE TABLE access_denials (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  user_sub    text,
  http_code   smallint NOT NULL CHECK (http_code IN (401, 403)),
  method      text NOT NULL,
  path        text NOT NULL,
  reason      text NOT NULL
);

INSERT INTO roles (name, description) VALUES
 ('admin',           'Responsable plateforme : tout lire, tout écrire, gérer les utilisateurs'),
 ('catalog_manager', 'Équipe catalogue : produits et prix, lecture des stocks'),
 ('analyst',         'BI et marketing : lecture seule'),
 ('logistics',       'Logistique : lecture commandes, écriture stocks et entrepôts, livreurs et tournées'),
 ('courier',         'Livreur : ses livraisons, validation par le code du client'),
 ('service_account', 'Compte technique entre services');

CREATE INDEX idx_denials_time ON access_denials (occurred_at DESC);

RESET ROLE;
