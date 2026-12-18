-- =====================================================================
-- Journal d'audit (service Logs, ADR-020). Exécuté en superutilisateur.
-- Le schéma appartient à postgres, PAS au service : svc_logs ne peut qu'ajouter et lire.
-- Même un service compromis ne peut ni modifier ni effacer une entrée ; la chaîne de hachage
-- (prev_hash, hash) permet en plus de détecter toute altération faite par un administrateur.
-- Exécuté une fois par init/00_roles_and_schemas.sh (volume vide), sans SET ROLE.
-- Produit : schéma audit, table audit.events et ses index ; droits SELECT + INSERT pour svc_logs,
-- SELECT pour backup_ro (table et séquence events_id_seq, lue par pg_dump). Rempli par le consommateur Kafka du service Logs (topic watchstore.audit.v1).
-- =====================================================================
CREATE SCHEMA audit AUTHORIZATION postgres;

CREATE TABLE audit.events (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source_key  char(64) NOT NULL UNIQUE,          -- empreinte du message Kafka : relecture sans doublon
  occurred_at timestamptz,
  recorded_at timestamptz NOT NULL DEFAULT now(),
  service     text,
  language    text,
  action      text NOT NULL,                     -- login_failed, access_denied, admin_role_changed...
  user_sub    text,                              -- identifiant technique, jamais un email client
  http_code   smallint,
  method      text,
  path        text,
  reason      text,
  trace_id    text,
  details     jsonb,
  prev_hash   char(64) NOT NULL,
  hash        char(64) NOT NULL UNIQUE
);
CREATE INDEX idx_audit_action_time ON audit.events (action, occurred_at DESC);
CREATE INDEX idx_audit_user ON audit.events (user_sub, occurred_at DESC);

GRANT USAGE ON SCHEMA audit TO svc_logs, backup_ro;
GRANT SELECT, INSERT ON audit.events TO svc_logs;
GRANT SELECT ON audit.events TO backup_ro;
-- Séquence de la colonne identité : pg_dump (make backup-check, rôle backup_ro) lit sa valeur courante
GRANT SELECT ON SEQUENCE audit.events_id_seq TO backup_ro;
-- Écrivain unique de la chaîne : verrou consultatif pg_advisory_xact_lock (aucun droit de table requis).
-- LOCK ... SHARE ROW EXCLUSIVE exigerait UPDATE, DELETE ou TRUNCATE : INSERT ne suffit pas.
REVOKE UPDATE, DELETE, TRUNCATE ON audit.events FROM svc_logs;

-- Test à rejouer en soutenance :
--   SET ROLE svc_logs; DELETE FROM audit.events;   => ERROR: permission denied for table events
