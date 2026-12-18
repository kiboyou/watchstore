# Matrice des droits WatchStore (L = lire, E = écrire, non = 403)

| Action (API) | admin | catalog_manager | analyst | logistics | courier | service_account |
|---|---|---|---|---|---|---|
| GET /v1/orders | L | non | L | L | non | L |
| POST /v1/orders | E | non | non | non | non | E (site marchand) |
| GET /v1/customers?email=, POST /v1/customers | L / E | non | non | non | non | L / E (svc-web, scope orders:create) |
| PATCH /v1/orders/{id}/status (preparing, cancelled ; shipped et delivered refusés : voir livraisons) | E | non | non | E | non | non |
| GET /v1/couriers, POST /v1/couriers, PATCH /v1/couriers/{id} | L / E | non | non | L / E | non | non |
| GET /v1/deliveries | L | non | L | L | non | non |
| POST /v1/deliveries (confier une commande, elle passe shipped) | E | non | non | E | non | non |
| GET /v1/deliveries/mine, POST /v1/deliveries/{id}/confirm (code client, commande delivered), POST /v1/deliveries/{id}/fail | non | non | non | non | L / E (ses livraisons seulement) | non |
| GraphQL : query products / product | L | L | L | L | non | L |
| GraphQL : brands | L | L | L | L | non | non |
| GraphQL : createProduct, updateProduct, archiveProduct, deleteProduct | E | E | non | non | non | non |
| GraphQL : launchBlackFriday | E | E | non | non | non | non |
| GET /v1/warehouses | L | non | L | L | non | non |
| GET /v1/inventory/{id} | L | L | L | L | non | L |
| PUT /v1/inventory/{id} | E | non | non | E | non | E (svc-catalog) |
| POST /v1/reservations (+ release, confirm) | E | non | non | non | non | E (svc-orders) |
| POST /v1/payments, GET /v1/payments/{id}, GET /v1/payments?order_id= | E / L | non | non | non | non | E / L (svc-orders, scope payments:charge) |
| GET /v1/dashboard/* | L | L | L | L | non | non |
| GET /v1/logistics/warehouses/fill-rate | L | non | L | L | non | non |
| GET /v1/platform/health, GET /v1/platform/pipeline | L | non | non | non | non | non |
| GET /v1/fraud/customers/{id} (interne, sans route Traefik) | L | non | non | non | non | L (svc-web, scope fraud:read) |
| /v1/admin/* : comptes (liste, création, activation, mot de passe, suppression), rôles, comptes techniques, accès refusés | E | non | non | non | non | non |
| POST /v1/admin/users avec roles = [courier] (compte livreur) | E | non | non | E | non | non |
| GET /v1/auth/me | L | L | L | L | L | L |
| GET /v1/logs/search, /trace, /stats | L | non | non | non | non | non |
| GET /v1/audit, /v1/audit/verify | L | non | non | non | non | non |

Comptes techniques et scopes : svc-orders {catalog:read, inventory:reserve, payments:charge},
svc-catalog {inventory:init, orders:exists}, svc-web {orders:create, fraud:read} (boutique services/shop-service et générateur
de trafic ; fraud:read : état de fraude d'un client lu au Dashboard avant le paiement). Source : services/auth-service/app/seed.py.
Les jobs PySpark (temps réel et lake) n'appellent aucune API : ils lisent Kafka et écrivent avec leur rôle PostgreSQL (svc_analytics).

Implémentation : dépendance `require_role("analyst", "admin")` en Python (libs/python), `JwtVerifier::requireRole` en PHP (libs/php, service Catalogue), directive `@auth`
vérifiée par le resolver en GraphQL. En cas de doute, refus (moindre droit).

Le code de livraison (4 chiffres) n'est renvoyé qu'au compte technique de la boutique (GET /v1/orders/{id} avec
service_account), qui ne le montre qu'au client (suivi par e-mail + référence) ; ni la logistique ni le livreur ne le voient.

## Quotas

| Où | Limite | Réponse au-delà | Comment l'intégrer |
|---|---|---|---|
| Toutes les routes `/v1/*` (Traefik, `gateway/traefik/dynamic.yml`) | 50 requêtes par seconde en moyenne, pointe 100, par adresse IP | `429 Too Many Requests` avec `Retry-After` | Attendre `Retry-After` puis rejouer ; avec une `Idempotency-Key`, rejouer une commande est sans risque |
| `POST /v1/auth/login` (Redis, service Auth) | Tentatives de connexion limitées par couple e-mail et adresse IP, sur une fenêtre fixe (compteur Redis avec expiration) | `429 TOO_MANY_ATTEMPTS` | Afficher « réessayez plus tard » |

Mesures : `tests/charge/README.md` (une rafale de 1 000 requêtes donne 850 réponses 429).
