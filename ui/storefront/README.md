# ui/storefront/ : boutique en ligne WatchStore (SolidJS)

## 1. Présentation et rôle

Site marchand public de WatchStore : accueil, catalogue par catégorie, recherche et tri, fiche produit avec stock en
direct, panier, paiement par carte (simulé ou Stripe en mode test), compte client facultatif et suivi de commande
sans compte. Application monopage TypeScript / SolidJS, compilée par Vite et servie par Nginx
(image construite par `ui/storefront/Dockerfile`, voir la section 9) sur **son propre port** (`STOREFRONT_PORT`,
8090 par défaut).

Elle est **totalement séparée** de la console d'exploitation [`ui/console/`](../console/README.md) (port de la gateway,
8080) : pas de Traefik, pas de JWT, pas de rôle. Le navigateur n'appelle qu'une API, `/api/...`, que le Nginx du
conteneur relaie vers le service [`shop`](../../services/shop-service/README.md) ; c'est shop qui parle aux services internes.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  NAV["Navigateur client"] -->|"http://localhost:8090"| NG["storefront<br/>Nginx :80"]
  NG -->|"fichiers statiques (dist/)"| NAV
  NG -->|"/api/ -> http://shop:8000"| SHOP["services/shop-service"]
  SHOP --> INT["catalog, inventory, orders (Saga),<br/>dashboard (fraude), auth"]
  SHOP --> PG[("PostgreSQL schéma shop")]
  NAV -->|"Stripe.js (mode test, facultatif)"| STRIPE["js.stripe.com / api.stripe.com"]
  NAV -->|"photos des montres"| MINIO["MinIO :9000"]
  CONSOLE["ui/console/ (console)<br/>Traefik :8080"] -.-|"aucun lien"| NG
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | Navigateur sur `${BIND_ADDRESS}:${STOREFRONT_PORT}` | HTTP |
| Sortant (serveur) | Nginx → `shop:8000` (`/api/`) | HTTP sur le réseau Docker |
| Sortant (navigateur) | `/api/...` (même origine, cookie `ws_session`) | HTTP JSON |
| Sortant (navigateur) | Stripe.js, Google Fonts, images MinIO `MINIO_PUBLIC_ORIGIN` (`http://localhost:${MINIO_API_PORT}`) | HTTPS / HTTP, autorisés par la CSP |

## 3. Structure détaillée

```
ui/storefront/
├── README.md
├── compose.yaml          conteneur storefront (inclus par compose.yaml racine)
├── index.html            page hôte, point d'entrée de Vite
├── package.json          dépendances et scripts npm
├── package-lock.json     versions exactes (npm ci)
├── tsconfig.json         TypeScript strict, JSX SolidJS
├── vite.config.ts        build et serveur de développement (proxy /api)
├── public/               fichiers copiés tels quels (favicon.svg)
└── src/                  code de l'application
    ├── index.tsx  App.tsx  api.ts  store.ts  payment.ts  format.ts
    ├── icons.tsx  ProductCard.tsx  WatchArt.tsx  styles.css
    └── pages/            Home, Listing, Product, Checkout, Confirmation, Account, Track
```

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | **Démarrage** : service `storefront`, image `watchstore/storefront:dev` (build `ui/storefront/Dockerfile`, arguments `NODE_VERSION`, `NGINX_VERSION`), port `${BIND_ADDRESS}:${STOREFRONT_PORT:-8090}:80`, dépend de `shop`, logs fluentd. |
| `index.html` | **Point d'entrée** HTML : `#root`, `src/index.tsx`, favicon, polices Cormorant Garamond et DM Sans. |
| `package.json` | Nom `watchstore-storefront` ; scripts `dev` (vite), `build` (`tsc --noEmit && vite build`), `preview`, `lint` (`tsc --noEmit`) ; dépendances `solid-js` 1.9.17, `@solidjs/router` 0.14.10 ; outils `vite` 5.4.21, `vite-plugin-solid`, `typescript` 5.9.3 (versions exactes, pas de `^`). JSON : pas d'en-tête possible. |
| `package-lock.json` | **Généré** par npm ; lu par `npm ci` dans l'image. Ne pas modifier à la main. |
| `tsconfig.json` | ES2022, `moduleResolution: bundler`, `jsx: preserve` + `jsxImportSource: solid-js`, `strict`, `noUncheckedIndexedAccess`, types `vite/client`, inclut `src/`. JSON : pas d'en-tête possible. |
| `vite.config.ts` | Plugin Solid, cible ES2022 ; dev sur le port 5174 avec proxy `/api` → `http://localhost:${STOREFRONT_PORT}` (lu dans le `.env` de la racine par `loadEnv`, 8090 par défaut). |
| `public/` | Voir [public/README.md](public/README.md). |
| `src/` | Voir [src/README.md](src/README.md). |

Pas de génération de types depuis `contracts/` (contrairement à la console) : les types de l'API sont écrits à la main
dans `src/api.ts`, car le service shop n'a pas encore de contrat OpenAPI. Pas de tests automatisés.

## 4. Fonctionnement technique et fonctionnel

- **Routage côté navigateur** (`src/App.tsx`, `@solidjs/router`) : `/`, `/montres/:category?`, `/montre/:id`,
  `/commande`, `/confirmation/:ref`, `/compte`, `/suivi`, `/assistant`. Nginx renvoie `index.html` pour toute route inconnue.
  Les pages autres que l'accueil sont chargées à la demande (`lazy`).
- **État** (`src/store.ts`) : panier dans `localStorage` (`watchstore.cart`), compte connecté (`GET /api/account/me`),
  tiroir du panier, notifications.
- **Paiement** (`src/payment.ts`, `pages/Checkout.tsx`) : le mode est donné par `GET /api/config`.
  - *Simulation* : numéro vérifié par la clé de Luhn ; seuls les 4 derniers chiffres et une empreinte SHA-256 quittent le
    navigateur (l'empreinte sert à la détection de fraude à compter les cartes). `4242 4242 4242 4242` est acceptée,
    une carte finissant par `0000` est refusée par Payments.
  - *Stripe (test)* : champ carte Stripe Elements dans un iframe, `createPaymentMethod` → `pm_...` envoyé à shop.
- **Idempotence** : un `checkout_id` (UUID) par tentative, gardé en `sessionStorage` (`watchstore.checkout_id`) :
  un double clic, un rechargement ou une panne réseau rejoue la même commande, sans second débit. La clé est oubliée
  après un succès ou une réponse définitive (402, 403, 409, 422).
- **Comptes facultatifs** : la commande en invité ne demande qu'un e-mail ; un compte créé avec le même e-mail retrouve
  toutes les commandes passées (rattachement par e-mail côté shop / Orders). Session = cookie HttpOnly.
- **Sécurité** (`ui/storefront/default.conf.template`) : CSP stricte (seuls Stripe.js et Google Fonts comme tiers),
  `X-Frame-Options DENY`, `nosniff`, corps limité à 64 ko ; aucune donnée de carte complète ne sort du navigateur.
- **Visuels** (`src/WatchArt.tsx`) : photo du catalogue si elle se charge, sinon une illustration SVG propre à chaque
  référence.

### Erreurs, carte et livraison

- **Erreurs** : `api.ts` donne un message clair pour chaque cas (réseau, délai de 20 s, 429 avec durée d'attente,
  5xx, validation 422 rattachée au champ concerné) ; `components/ErrorState.tsx` affiche le bloc d'erreur avec
  « Réessayer » quand la panne est passagère (catalogue, fiche, compte, suivi, paiement) ; une page qui plante affiche
  un écran de secours (ErrorBoundary d'`App.tsx`) ; une adresse inconnue affiche une vraie page 404 (`pages/NotFound.tsx`).
- **Paiement** : adresse de livraison obligatoire ; numéro de carte limité aux chiffres et à la longueur du réseau
  (16, ou 15 pour American Express groupé 4-6-5), cryptogramme de 3 ou 4 chiffres, mois 01 à 12 ; chaque champ est
  vérifié quand on le quitte, le premier champ en erreur reçoit le curseur. Carte refusée 3 fois : `CARD_BLOCKED`.
- **Suivi** (`/suivi`) : adresse, livreur et **code à 4 chiffres à donner au livreur**, puis « Livrée le… ».

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  autonumber
  participant U as Visiteur
  participant B as Boutique (navigateur)
  participant N as Nginx storefront
  participant S as shop
  U->>B: /montres, /montre/WS-000001
  B->>N: GET /api/products, /api/products/WS-000001
  N->>S: relais (X-Real-IP)
  S-->>B: produits (catalogue GraphQL) + available (stock)
  U->>B: Ajouter au panier (localStorage)
  U->>B: /commande, Payer
  B->>B: Luhn + empreinte SHA-256 (ou Stripe pm_...)
  B->>N: POST /api/checkout (checkout_id, lignes, carte)
  N->>S: relais
  S-->>B: 201 {order_ref} / 402 / 403 / 409
  B->>U: /confirmation/WS-2026-000123
  U->>B: /suivi (e-mail + référence)
  B->>S: GET /api/orders/lookup
```

## 6. Démarrage et exécution

Lancée par le socle : `make up` construit et démarre `storefront` et `shop`. Ouvrir `http://localhost:8090`
(`STOREFRONT_PORT`). `make urls` ne l'affiche pas encore.

```bash
docker compose up -d --build storefront          # reconstruire après une modification de src/
docker compose logs -f storefront                # logs d'accès Nginx (ou make logs s=storefront)

# Développement avec rechargement à chaud (la pile doit tourner : le proxy vise le conteneur sur STOREFRONT_PORT)
cd storefront && npm ci && npm run dev           # http://localhost:5174
npm run lint                                     # vérification TypeScript
```

| Variable (`.env.example`) | Rôle | Défaut |
|---|---|---|
| `STOREFRONT_PORT` | Port publié de la boutique (et cible du proxy `/api` de `npm run dev`) | `8090` |
| `BIND_ADDRESS` | Adresse d'écoute | `127.0.0.1` |
| `NODE_VERSION`, `NGINX_VERSION` | Versions de l'image (build) | `22`, `1.27-alpine` |
| `STRIPE_PUBLISHABLE_KEY` (service shop) | Active le champ carte Stripe (clé `pk_test_...`) | vide (simulation) |
| `STRIPE_SECRET_KEY` (service payments) | Débit Stripe en mode test | vide (simulation) |

## 7. Exemples pratiques

```bash
curl -sI localhost:8090/montres | head -1                 # HTTP/1.1 200 OK (index.html, routage SPA)
curl -sI localhost:8090/ | grep -i content-security       # CSP du gabarit Nginx
curl -s localhost:8090/api/config                         # {"stripe_publishable_key":null,"payment_provider":"simulation"}
```

Scénarios de démonstration :

| Scénario | Étapes |
|---|---|
| Achat accepté | ajouter une montre, payer avec `4242 4242 4242 4242`, date future, cryptogramme quelconque |
| Paiement refusé | carte `4000 0000 0200 0000` (finit par 0000) : message « Votre paiement a été refusé » |
| Blocage anti-fraude (profil `stream`) | trois refus en moins de 10 minutes avec le même e-mail ; une fois l'alerte `fraud_repeated_refusals` écrite par Spark Structured Streaming (fenêtre glissante d'une minute, retard toléré de 2 min : compter quelques minutes), une carte valide reçoit 403 « Paiement temporairement bloqué » pendant 30 min |
| Suivi sans compte | `/suivi`, e-mail + référence affichée à la confirmation |
| Assistante (profil `assistant`, `make up-assistant`) | bulle « Une question ? » en bas à droite ou page `/assistant` ; réponses de [`services/assistant-service`](../../services/assistant-service/README.md) relayées par Nginx sous `/api/assistant/` (flux SSE) ; sans le profil, la bulle n'apparaît pas |

| Pour… | Ouvrir |
|---|---|
| Ajouter une page | `src/pages/<Page>.tsx` puis une `<Route>` dans `src/App.tsx` |
| Ajouter un appel API | `src/api.ts` (et la route dans `services/shop-service/app/main.py`) |
| Changer le style | `src/styles.css` (variables de `:root`) |
| Changer les catégories, libellés, statuts | `src/format.ts` |
| Autoriser un nouveau domaine tiers | CSP de `ui/storefront/default.conf.template` |

## 8. Guide de navigation et de maintenance

- Ajouter une fonctionnalité : page dans `src/pages/`, état partagé dans `src/store.ts`, appel dans `src/api.ts`, route
  serveur dans `services/shop-service`. La boutique ne doit jamais appeler un service `/v1` directement.
- Logs : `make logs s=storefront` (accès Nginx) et `make logs s=shop` (API) ; dans Grafana, Loki `{service="shop"}`.
- Erreurs fréquentes :
  - « Le catalogue est momentanément indisponible » : shop ou catalog arrêté (`make logs s=shop`).
  - Photos absentes : MinIO non joignable depuis le navigateur sur `localhost:${MINIO_API_PORT}` (illustration SVG
    affichée à la place) ; la CSP n'autorise que `MINIO_PUBLIC_ORIGIN`.
  - Champ Stripe vide : clé `pk_test_...` invalide ou Stripe.js bloqué ; vider `STRIPE_PUBLISHABLE_KEY` revient à la
    simulation.
  - Échec du build de l'image : `docker compose build storefront --progress=plain` et lire la sortie de `tsc`.
- Pièges : l'origine des photos autorisée par la CSP est `MINIO_PUBLIC_ORIGIN` (voir le README de l'image) ;
  aucune clé Stripe live.

## 9. Image Docker

`ui/storefront/Dockerfile` construit l'image `watchstore/storefront:dev` (Node pour construire, Nginx pour servir).
Ce Nginx est aussi le relais de l'API : `/api/` part vers le service `shop` (`http://shop:8000`). Le port 80 est publié
sur `${BIND_ADDRESS}:${STOREFRONT_PORT}` (8090) **sans Traefik**.

```mermaid
flowchart LR
  SF["ui/storefront/ (SolidJS)"] --> BUILD["étape node<br/>npm ci + npm run build"]
  BUILD -->|"dist/"| NG["étape nginx<br/>conf.d/default.conf"]
  NAV["Navigateur"] -->|"http://localhost:8090"| NG
  NG -->|"/api/ vers http://shop:8000"| SHOP["shop"]
```

| Fichier | Rôle |
|---|---|
| `Dockerfile` | Étape `node:${NODE_VERSION}-alpine` : `npm ci` (ou `npm install`), `npm run build` (`tsc --noEmit && vite build`). Étape `nginx:${NGINX_VERSION}` : `ENV MINIO_PUBLIC_ORIGIN=http://localhost:9000`, gabarit dans `/etc/nginx/templates/`, `dist/` dans `/usr/share/nginx/html`, `HEALTHCHECK` wget sur `http://127.0.0.1/` |
| `default.conf.template` | Port 80 : `/api/` vers `shop:8000` (`Host`, `X-Real-IP`, `X-Forwarded-For`, lecture 30 s) ; application monopage ; cache 7 jours des fichiers statiques ; CSP et en-têtes de sécurité ; `server_tokens off` ; corps limité à 64 ko |

- Contrairement à la console : aucune génération depuis `contracts/` et aucune page d'attente.
- CSP : scripts et cadres Stripe, connexions `api.stripe.com`, images `${MINIO_PUBLIC_ORIGIN}` (photos MinIO,
  `http://localhost:${MINIO_API_PORT}` posé par `ui/storefront/compose.yaml`), Google Fonts. S'y ajoutent
  `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options DENY`, déclarés au niveau `server`.
- Piège : un `location` qui déclare son propre `add_header` n'hérite plus de ceux du `server`.

| Variable | Rôle | Défaut |
|---|---|---|
| `NODE_VERSION` / `NGINX_VERSION` (build) | versions, partagées avec la console | `22` / `1.27-alpine` |
| `STOREFRONT_PORT` | port publié | `8090` |
| `MINIO_PUBLIC_ORIGIN` | origine des photos autorisée par la CSP | `http://localhost:9000` |

```bash
docker compose build storefront && docker compose up -d storefront   # ou make restart s=storefront
curl -sI http://localhost:8090/ | grep -iE 'content-security|x-frame'
```

---
Liens : [README parent (ui/)](../README.md) · [public/](public/README.md) · [src/](src/README.md) · [services/shop-service](../../services/shop-service/README.md) · [ui/console/ (console)](../console/README.md)
