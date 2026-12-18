# services/catalog-service/public : racine web du catalogue

## 1. Présentation et rôle

Racine web servie par **FrankenPHP** (Caddy + PHP, image `services/catalog-service`) dans le conteneur `catalog`,
sur le port 8000. Elle ne contient que le contrôleur frontal `index.php` : toute requête HTTP qui ne
correspond pas à un fichier statique y aboutit et est confiée au noyau Symfony (`App\Kernel`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["Traefik<br/>/v1/catalog"] -->|"HTTP :8000"| FP["FrankenPHP"]
  O["orders (Saga)"] -->|"HTTP :8000 direct"| FP
  P["Prometheus / healthcheck"] -->|"/metrics, /healthz"| FP
  FP --> IDX["public/index.php"]
  IDX -->|"symfony/runtime"| K["App\\Kernel → src/Controller"]
```

Entrant : Traefik (route `/v1/catalog`), Orders (`http://catalog:8000`), Prometheus et le healthcheck Docker.
Sortant : le noyau Symfony (`src/`), qui fait ensuite les appels MongoDB, Redis et HTTP.

## 3. Structure détaillée

```
public/
└── index.php
```

| Fichier | Rôle |
|---|---|
| `index.php` | **Point d'entrée** HTTP : charge `vendor/autoload_runtime.php` et renvoie une fonction qui crée `App\Kernel` avec `APP_ENV` et `APP_DEBUG` du contexte. |
| `README.md` | Cette documentation (remarque : comme tout fichier de `public/`, FrankenPHP peut la servir en statique sur le port 8000 interne ; elle n'est pas joignable par la gateway, qui ne publie que `/v1/catalog`). |

## 4. Fonctionnement technique et fonctionnel

`symfony/runtime` lit l'environnement (pas de `.env` : `disable_dotenv` dans `composer.json`), appelle la
fonction renvoyée par `index.php`, puis fait traiter la requête par le noyau et envoie la réponse.
`APP_ENV=prod` est posé par l'image ; le mode debug est donc désactivé. FrankenPHP tourne en mode classique :
chaque requête repart d'un processus PHP propre, d'où le stockage dans Redis de tout état partagé
(métriques, disjoncteur, jeton de service).

## 5. Flux de données et interactions

1. FrankenPHP reçoit la requête sur `:8000` et exécute `index.php`.
2. Le runtime construit `App\Kernel`, qui charge `config/` et route vers `GraphQLController` ou `OpsController`.
3. Les écouteurs (`TelemetrySubscriber`, `AccessDeniedListener`) encadrent le traitement.
4. La réponse JSON (ou texte Prometheus) repart par FrankenPHP.

## 6. Démarrage et exécution

Lancé avec le service : `make up` ou `docker compose up -d --build catalog`. Le healthcheck de l'image appelle
`http://localhost:8000/healthz` toutes les 10 s.

| Variable | Rôle | Défaut |
|---|---|---|
| `APP_ENV` | environnement Symfony | `prod` (image) |
| `APP_DEBUG` | mode debug | déduit de `APP_ENV` par symfony/runtime |
| `SERVER_NAME` | adresse d'écoute de FrankenPHP | `:8000` (image) |

## 7. Exemples pratiques

```bash
docker compose exec catalog php -r 'echo file_get_contents("http://localhost:8000/healthz");'
# {"status":"ok","service":"catalog"}
curl -s -X POST http://localhost:8080/v1/catalog/graphql -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"query":"{ brands }"}'
# {"data":{"brands":["…","…"]}}
```

| Pour… | Ouvrir |
|---|---|
| ajouter une route | `src/Controller/` (pas ce dossier) |
| changer le serveur ou les extensions PHP | `services/catalog-service/Dockerfile` |

## 8. Guide de navigation et de maintenance

- Ne pas modifier `index.php` : c'est le contrôleur frontal standard de Symfony.
- Ne pas déposer de fichier sensible dans `public/` : tout y est servable en statique.
- En cas de page d'erreur 500 sans détail : `make logs s=catalog` (le mode debug est désactivé en prod).

Liens : [README parent](../README.md)
