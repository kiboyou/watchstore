# data/databases/pgadmin

## 1. Présentation et rôle

`servers.json` déclare le serveur PostgreSQL dans pgAdmin (hôte `postgres`, pas `localhost`). Le mot de passe est
demandé à la première connexion : `POSTGRES_PASSWORD` du `.env`. pgAdmin (image `dpage/pgadmin4:${PGADMIN_VERSION}`
= 8.12) fait partie du socle (`data/databases/compose.yaml`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  U["Navigateur<br/>http://localhost:5050"] --> PA["pgadmin"]
  J["servers.json"] -->|"/pgadmin4/servers.json"| PA
  PA -->|"SQL, utilisateur postgres"| PG[("postgres:5432 / watchstore")]
```

Montage : `./data/databases/pgadmin/servers.json` → `/pgadmin4/servers.json:ro`, volume `pgadmindata`. `pgadmin` attend que
`postgres` soit sain.

## 3. Structure détaillée

```
data/databases/pgadmin/
└── servers.json
```

| Fichier | Rôle |
|---|---|
| `servers.json` | serveur `1` : nom « WatchStore », groupe « WatchStore », hôte `postgres`, port 5432, base de maintenance `watchstore`, utilisateur `postgres`, `SSLMode: prefer` (JSON : pas de commentaire possible) |

## 4. Fonctionnement technique et fonctionnel

L'image importe `/pgadmin4/servers.json` au premier démarrage (base interne de pgAdmin vide). Configuration du
conteneur : mode bureau (`PGADMIN_CONFIG_SERVER_MODE=False`), sans mot de passe maître, domaine `.local` autorisé
pour l'email de connexion (`admin@watchstore.local`).

## 5. Flux de données et interactions

pgAdmin se connecte à PostgreSQL par le réseau Docker (`postgres:5432`), avec le superutilisateur : il voit tous
les schémas. Aucun autre composant n'en dépend.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `PGADMIN_VERSION` | version | `8.12` |
| `PGADMIN_PORT` | port hôte | `5050` |
| `PGADMIN_EMAIL` / `PGADMIN_PASSWORD` | connexion à pgAdmin | `admin@watchstore.local` / `CHANGE_ME` |
| `POSTGRES_PASSWORD` | mot de passe demandé pour le serveur « WatchStore » | `CHANGE_ME` |

`make up`, puis http://localhost:5050.

## 7. Exemples pratiques

Servers > WatchStore > watchstore > Schemas > orders > Tables : voir les partitions `orders_AAAA_MM`. Outil
« Query Tool » : `SELECT * FROM analytics.alerts ORDER BY detected_at DESC LIMIT 10;`.

## 8. Guide de navigation et de maintenance

- Modifier `servers.json` n'a d'effet que sur un volume `pgadmindata` neuf : `docker compose rm -sf pgadmin &&
  docker volume rm watchstore_pgadmindata && docker compose up -d pgadmin`.
- Pièges : utiliser l'hôte `postgres` (nom du service), pas `localhost` (qui désigne le conteneur pgAdmin).
- Logs : `docker compose logs pgadmin`.

---
Parent : [infra](../README.md)
