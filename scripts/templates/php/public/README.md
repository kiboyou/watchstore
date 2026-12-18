# public : racine web du service __NAME__ (modèle PHP)

> Dossier du modèle `scripts/templates/php`, copié tel quel dans `services/__DIR__/public/` par
> `make new-service` (le nom et la route sont substitués dans les fichiers `.php` et `.md`).

## 1. Présentation et rôle

Racine web servie par FrankenPHP (image construite par le `Dockerfile` du service, port 8000). Elle contient le point d'entrée
provisoire `index.php`, qui permet au service généré de démarrer, de passer son healthcheck et d'être
collecté par Prometheus avant même d'avoir du code métier.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["Traefik __ROUTE__"] -->|"HTTP :8000"| IDX["public/index.php"]
  HC["healthcheck de l'image"] -->|"GET /healthz"| IDX
  P["Prometheus"] -->|"GET /metrics"| IDX
  IDX -->|"ligne JSON stdout"| FB["Fluent Bit → Loki"]
```

## 3. Structure détaillée

```
public/
├── README.md
└── index.php
```

| Fichier | Rôle |
|---|---|
| `index.php` | **Point d'entrée** provisoire : log JSON de la requête, `/healthz`, `/metrics`, 404 au format commun pour le reste. |
| `README.md` | Ce fichier (servable en statique par FrankenPHP, comme tout fichier de `public/`). |

## 4. Fonctionnement technique et fonctionnel

| Chemin | Réponse |
|---|---|
| `/healthz` | `200` `{"status":"ok","service":"<SERVICE_NAME>"}` |
| `/metrics` | `200` `text/plain; version=0.0.4` : `watchstore_up 1` (sans label : Prometheus ajoute `service` à la collecte) |
| tout autre chemin | `404` `{"code":"NOT_FOUND","message":"Route non implémentée","trace_id":null}` |

Chaque requête écrit d'abord `{"ts","level":"info","service","language":"php","category":"access","msg":"request","method","path"}`
sur la sortie standard. Pas d'authentification ici : Traefik a déjà fait vérifier le jeton par Auth.

## 5. Flux de données et interactions

Requête HTTP → FrankenPHP → `index.php` → log JSON (stdout → Fluent Bit → Loki) → réponse JSON ou texte.

## 6. Démarrage et exécution

Démarré avec le service généré : `docker compose up -d --build <nom>`.

| Variable | Rôle | Défaut |
|---|---|---|
| `SERVICE_NAME` | nom écrit dans les logs et les réponses | posée par le `compose.yaml` généré ; sinon le nom substitué dans le code |

## 7. Exemples pratiques

```bash
docker compose exec <nom> php -r 'echo file_get_contents("http://localhost:8000/metrics");'
# # HELP watchstore_up Service démarré
# # TYPE watchstore_up gauge
# watchstore_up 1
```

## 8. Guide de navigation et de maintenance

- Avec un projet Symfony, remplacer `index.php` par le contrôleur frontal standard (voir
  `services/catalog-service/public/index.php`) et déplacer `/healthz` et `/metrics` dans un contrôleur.
- Ne pas déposer de fichier sensible dans `public/`.

Liens : [README parent](../README.md)
