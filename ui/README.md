# ui/ : les deux interfaces web

## 1. Présentation et rôle

Ce dossier contient les deux fronts TypeScript / SolidJS de WatchStore. Ils ne partagent aucun code et ne servent
pas le même public :

| Dossier | Public | Conteneur (nom d'hôte) | Adresse | Parle à | README |
|---|---|---|---|---|---|
| `console/` | équipe interne (admin, analyste, logistique, gestion du catalogue) | `frontend` | `http://localhost:8080` (Traefik) | API `/v1/...` des services, avec un JWT | [console/README.md](console/README.md) |
| `storefront/` | clients de la boutique | `storefront` | `http://localhost:8090` (son propre Nginx) | `/api/...` relayé vers le service `shop`, cookie de session | [storefront/README.md](storefront/README.md) |

La console compte huit onglets filtrés par rôle (Vue d'ensemble, Commandes, Catalogue, Logistique, Observabilité,
Flux & orchestration, Outils, Comptes & accès). La boutique propose catalogue, fiche produit, panier, paiement
(simulé ou Stripe en mode test), compte client et suivi de commande.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  EQ["Navigateur équipe"] -->|":8080"| TR["Traefik"]
  TR -->|"/ (priorité 1)"| CON["console<br/>(frontend, Nginx)"]
  TR -->|"/v1/..."| SVC["services, API Dashboard"]
  SVC -->|"SSE alertes"| EQ
  CL["Navigateur client"] -->|":8090"| SF["storefront<br/>(Nginx)"]
  SF -->|"/api/ vers shop:8000"| SHOP["shop"]
  SHOP --> SVC
```

## 3. Structure détaillée

```
ui/
├── README.md
├── console/       compose.yaml, Dockerfile, nginx.conf, placeholder.html, package.json, src/, public/, scripts/
└── storefront/    compose.yaml, Dockerfile, default.conf.template, package.json, src/, public/
```

Chaque front a son `compose.yaml` (inclus par `docker-compose.yml`) et son `Dockerfile` (Node pour construire, Nginx
pour servir). Le détail de chaque image est dans la section « Image Docker » de son README.

## 4. Fonctionnement technique et fonctionnel

- **Console** : types TypeScript générés depuis `contracts/openapi` (`npm run gen:api`) ; un contrat qui casse le
  front fait échouer `npm run build`. Une seule origine avec l'API : pas de CORS. Jeton gardé en mémoire et renouvelé.
- **Boutique** : aucun jeton dans le navigateur ; le service `shop` porte le compte technique `svc-web`. CSP limitée
  à Stripe.js, Google Fonts et aux photos MinIO.
- Les deux images partagent `NODE_VERSION` et `NGINX_VERSION`.

## 5. Flux de données et interactions

Console : navigateur, Traefik, service (après ForwardAuth vers Auth), réponse JSON ; les alertes arrivent en
Server-Sent Events depuis l'API Dashboard. Boutique : navigateur, Nginx du storefront, `shop`, puis catalog, inventory,
orders (Saga) et dashboard (état de fraude).

## 6. Démarrage et exécution

```bash
make up                         # les deux fronts démarrent avec le socle
make restart s=frontend         # console après modification
make restart s=storefront       # boutique après modification
cd ui/console && npm ci && npm run dev      # développement local (Node 22)
```

| Variable | Rôle | Défaut |
|---|---|---|
| `GATEWAY_PORT` | adresse de la console | `8080` |
| `STOREFRONT_PORT` | adresse de la boutique | `8090` |
| `NODE_VERSION`, `NGINX_VERSION` | build et service des deux images | `22`, `1.27-alpine` |

## 7. Exemples pratiques

```bash
curl -s http://localhost:8080/tools.json        # ports des consoles (page Outils)
curl -s http://localhost:8090/api/config        # réponse de shop, relayée par le Nginx de la boutique
```

## 8. Guide de navigation et de maintenance

- CI : job `front` de `.github/workflows/ci.yml` (console : `npm ci && npm run build`).
- Logs : `make logs s=frontend`, `make logs s=storefront`.
- Choix de la pile : [ADR-017](../docs/adr/adr-017.md).

---
Liens : [README racine](../README.md) · [console](console/README.md) · [storefront](storefront/README.md) ·
[services/shop-service](../services/shop-service/README.md)
