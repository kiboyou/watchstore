# Front (TypeScript / SolidJS)

Console d'exploitation de WatchStore : SolidJS + `@solidjs/router`, construite par Vite, servie par Nginx derrière
la gateway Traefik. Choix de la pile : [ADR-017](../../docs/adr/adr-017.md). Identité visuelle : logo montre sur fond
émeraude (`src/components/Brand.tsx`, `public/favicon.svg`), thème vert émeraude **clair ou sombre** (préférence du
système, bascule mémorisée dans le navigateur).

> Ne pas confondre avec la **boutique en ligne** destinée aux clients, [`ui/storefront/`](../storefront/) : autre front
> SolidJS, servi sur son propre port (`STOREFRONT_PORT`, 8090 par défaut) et relié au service `shop`. La console
> (ce dossier) reste servie par la gateway (`GATEWAY_PORT`) et ne partage aucun code avec la boutique.

> La console compte **huit** onglets : les cinq de l'ADR-017 (Vue d'ensemble, Commandes, Catalogue, Logistique,
> Observabilité) plus Flux & orchestration, Outils et Comptes & accès (réservés à `admin`) ; l'ADR-017 porte une
> note d'évolution en ce sens.

## 1. Présentation et rôle

Le front est l'unique interface graphique de la plateforme. Il permet, selon le rôle de la personne connectée :

- de suivre les ventes du jour en temps réel (KPI calculés par Spark Structured Streaming, comparés à hier à la même heure) ;
- de consulter et faire avancer les commandes (préparation, expédition, livraison, annulation) ;
- de lire et éditer le catalogue de montres (GraphQL, union des attributs par type de montre) ;
- de surveiller le remplissage des entrepôts et les stocks sous le seuil ;
- de recevoir les **alertes en direct** (Server-Sent Events) avec un son, un toast et la cloche de notifications
  (non lues depuis la dernière ouverture), y compris les alertes de **fraude** par client (`fraud_*`, job Spark
  `fraud_detection`) ;
- d'exporter en CSV (Excel) les tableaux filtrés (commandes, comptes, accès refusés, santé, audit) ;
- pour l'administrateur : voir toute la chaîne de données (API → Debezium → Kafka → Spark Structured Streaming → lake), la santé des
  services, les logs (Loki) et le journal d'audit, les consoles techniques, et gérer comptes et rôles.

Principes :

- **Contrats d'abord** : les types des API REST sont **générés depuis `contracts/openapi`** ; si un contrat
  change et que le front ne suit pas, `npm run build` échoue. Le catalogue est lu en GraphQL avec l'union des
  attributs.
- **Une seule origine** : le front et l'API sont servis par la même gateway (`http://localhost:8080`), les
  appels partent vers `/v1/...` en chemin relatif : pas de CORS, pas d'URL d'API à configurer.
- **Sécurité** : la session est gardée dans `sessionStorage` (effacée à la fermeture de l'onglet) et les jetons sont renouvelés avant expiration. Les onglets sont filtrés selon le
  rôle par confort ; les API contrôlent toujours les droits (403).
- **Interface auto-explicative** : chaque KPI, carte et colonne porte une aide « i » (`Hint`, `data-tip`) ; tout
  élément sans explication reçoit au moins un `title` automatique (`src/lib/autotitle.ts`). Les listes affichent
  des squelettes au premier chargement seulement (`src/components/Loader.tsx`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  U["Navigateur"] -->|"HTTP :8080"| T["Traefik (gateway)"]
  T -->|"PathPrefix / (priorité 1)"| N["frontend : Nginx<br/>dist/ + /tools.json"]
  T -->|"/v1/auth, /v1/admin"| AU["auth (Python)"]
  T -->|"/v1/orders"| OR["orders (Python)"]
  T -->|"/v1/inventory"| IN["inventory (Python)"]
  T -->|"/v1/catalog/graphql"| CA["catalog (PHP, GraphQL)"]
  T -->|"/v1/dashboard, /v1/logistics, /v1/platform<br/>dont SSE alerts/stream"| DA["dashboard (Python)"]
  T -->|"/v1/logs, /v1/audit"| LO["logs (Python)"]
  C["contracts/openapi/*.v1.yaml"] -.->|"gen-api.mjs (build)"| N
  N -.->|"logs fluentd"| FB["Fluent Bit → Loki"]
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | Navigateur, via Traefik (routeur `frontend`, `PathPrefix(/)`, priorité 1 = la plus basse) | HTTP |
| Sortant (navigateur) | auth, orders, inventory, dashboard, logs | REST JSON `/v1/...` + `Authorization: Bearer` |
| Sortant (navigateur) | catalog | GraphQL `POST /v1/catalog/graphql` |
| Sortant (navigateur) | dashboard | SSE `GET /v1/dashboard/alerts/stream` (lu avec `fetch` en flux) |
| Sortant (navigateur) | consoles (Swagger, Traefik, pgAdmin…) | sonde `fetch` « no-cors » sur leurs ports (page Outils) |
| Build | `contracts/openapi/*.v1.yaml` | fichiers → types TypeScript |
| Logs | Fluent Bit (driver Docker `fluentd`) | Forward |

Les services ne connaissent pas le front : il ne fait que consommer leurs contrats. Le paiement n'est jamais
appelé par le front (types `payments` générés mais aucun client créé).

## 3. Structure détaillée

```
ui/console/
├── README.md
├── .gitignore               # src/api/generated/, node_modules/, dist/
├── compose.yaml             # service « frontend » (inclus par le compose.yaml racine)
├── index.html               # page hôte de l'application monopage (entrée Vite, favicon, thème avant rendu)
├── package.json             # dépendances et scripts npm
├── package-lock.json        # versions figées (npm ci)
├── tsconfig.json            # TypeScript strict, JSX SolidJS
├── vite.config.ts           # Vite : plugin Solid, proxy /v1 en dev
├── public/
│   └── favicon.svg          # icône de l'onglet (copiée telle quelle dans dist/)
├── scripts/
│   └── gen-api.mjs          # contrats OpenAPI → src/api/generated/*.ts
└── src/
    ├── index.tsx            # point d'entrée : monte <App /> dans #root
    ├── App.tsx              # routeur, garde d'authentification, coquille (menu, en-tête, toasts)
    ├── styles.css           # thème émeraude clair / sombre (variables :root) et styles des écrans
    ├── layout.css           # structure : sidebar (accordéon, rail, tiroir), en-tête, popovers, infobulles, connexion
    ├── api/
    │   ├── client.ts        # clients openapi-fetch typés + gql()
    │   └── generated/       # GÉNÉRÉ, non suivi par git (auth, dashboard, inventory, logs, orders, payments .ts)
    ├── components/          # Brand (Logo, ThemeButton), DataTable (+ Select, Person, Pill, IconAction), Freshness,
    │                        # Loader (Spinner, squelettes, Empty, Hint), ProductForm, RoleGuard
    ├── lib/                 # auth (session JWT), sse, alerts, todo, format, theme (+ stored), autotitle
    └── pages/               # un fichier par onglet + Login
```

| Fichier / dossier | Rôle |
|---|---|
| `compose.yaml` | Service `frontend` : build de `ui/console/Dockerfile` (contexte = racine), image `watchstore/frontend:dev`, labels Traefik, variables `*_PORT` pour `/tools.json`, logs fluentd. **Fichier de démarrage.** |
| `index.html` | Page hôte : `<div id="root">`, script `/src/index.tsx`, polices Google (DM Sans, JetBrains Mono), favicon `/favicon.svg`, `theme-color` émeraude, petit script qui pose `<html data-theme>` depuis `localStorage` avant le premier rendu. **Point d'entrée Vite.** |
| `package.json` | Scripts `gen:api`, `dev`, `build`, `preview`, `test`, `lint` ; dépendances `solid-js`, `@solidjs/router`, `openapi-fetch` ; outils `vite`, `vite-plugin-solid`, `typescript`, `openapi-typescript`, `vitest`. **Config.** |
| `package-lock.json` | Arbre de dépendances figé, utilisé par `npm ci` (CI et image). |
| `tsconfig.json` | `strict`, `noUncheckedIndexedAccess`, `jsx: preserve` + `jsxImportSource: solid-js`, `moduleResolution: bundler`, `include: ["src"]`. **Config.** |
| `vite.config.ts` | Plugin Solid, serveur de dev port 5173 avec proxy `/v1` → `http://localhost:8080`, build `es2022`, tests Vitest en environnement `node`. **Config.** |
| `.gitignore` | Exclut les types générés, `node_modules/`, `dist/`. |
| [`public/`](public/README.md) | Fichiers statiques copiés sans transformation à la racine de `dist/` : `favicon.svg`. |
| [`scripts/`](scripts/README.md) | `gen-api.mjs` : génération des types depuis les contrats. |
| [`src/`](src/README.md) | Code de l'application (entrée, routeur, `styles.css`, `layout.css`). |
| [`src/api/`](src/api/README.md) | Clients HTTP typés et GraphQL ; `generated/` = **fichiers générés**. |
| [`src/components/`](src/components/README.md) | Composants réutilisables (logo et bouton de thème, tableaux avec export CSV, loaders et aides « i », badges, formulaire produit, garde de rôle). |
| [`src/lib/`](src/lib/README.md) | État et services transverses : session JWT, SSE, alertes sonores, compteurs « À traiter », formats, thème clair/sombre et état d'interface mémorisé, infobulles automatiques. |
| [`src/pages/`](src/pages/README.md) | Les huit onglets et l'écran de connexion. |

Image de production : `Dockerfile`, `nginx.conf`, `placeholder.html` de ce dossier (voir la section 9,
« Image Docker »).

## 4. Fonctionnement technique et fonctionnel

### Onglets, routes et rôles

La table `SECTIONS` de `src/App.tsx` filtre la barre latérale selon le rôle (reflet de
[`docs/security/rbac_matrix.md`](../../docs/security/rbac_matrix.md)). Toute route inconnue redirige vers `/`.

| Section | Onglet (route) | Rôles | Pastille « À traiter » | Fichier |
|---|---|---|---|---|
| Pilotage | Vue d'ensemble (`/`) | admin, catalog_manager, analyst, logistics | alertes critiques (1 h) | `pages/Overview.tsx` |
| Ventes | Commandes (`/commandes`) | admin, analyst, logistics | paiements refusés du jour | `pages/Orders.tsx` |
| Ventes | Catalogue (`/catalogue`) | admin, catalog_manager, analyst, logistics | — | `pages/Catalog.tsx` |
| Opérations | Logistique (`/logistique`) | admin, analyst, logistics | produits sous le seuil | `pages/Logistics.tsx` |
| Plateforme | Flux & orchestration (`/flux`) | admin | — | `pages/Flow.tsx` |
| Plateforme | Observabilité (`/observabilite`) | admin | services dégradés | `pages/Observability.tsx` |
| Plateforme | Outils (`/outils`) | admin | — | `pages/Tools.tsx` |
| Plateforme | Comptes & accès (`/admin`) | admin | — | `pages/Admin.tsx` |

`service_account` (comptes techniques) n'a aucun onglet. Masquer un onglet ou un bouton (`RoleGuard`) n'est
qu'un confort : une route saisie à la main affiche la page, mais l'API répond 403 (ou `FORBIDDEN` en GraphQL).

### Coquille et interface (`src/App.tsx`, `src/layout.css`)

- **Barre latérale** : sections en accordéon (la section de la page affichée reste ouverte), repliable en **rail**
  d'icônes (libellés en infobulle), **tiroir** sur petit écran (bouton burger, fermeture par Échap ou clic sur le fond).
- **En-tête** : fil d'Ariane, « Aller à… » (palette Ctrl/⌘ + K), indicateur LIVE, horloge, son des alertes,
  bascule clair/sombre (`ThemeButton`), cloche de notifications (`Bell` : 20 dernières alertes hors `info`, compteur
  de non lues, « Tout marquer lu », lien vers le journal), menu de compte, barre de progression pendant le
  chargement d'une page (pages découpées en `lazy()`).
- **Thème** : variables CSS de `styles.css` (`:root` clair ; sombre via `prefers-color-scheme` ou
  `:root[data-theme="dark"]`) ; `lib/theme.ts` bascule l'attribut, `index.html` le pose avant le rendu.
- **Aides** : `Hint` (« i ») et `data-tip` (infobulle CSS au survol et au focus), `title` automatique pour le reste.
- **Tableaux** : `DataTable` trie, filtre, pagine et **exporte en CSV** (séparateur `;`, BOM UTF-8) les lignes filtrées.

État d'interface mémorisé dans `localStorage` (jamais le jeton) :

| Clé | Contenu | Écrite par |
|---|---|---|
| `watchstore.theme` | `light` ou `dark` | `lib/theme.ts` (`toggleTheme`) ; lue par `index.html` |
| `watchstore.sidebar.rail` | menu replié (booléen JSON) | `App.tsx` via `stored()` |
| `watchstore.sidebar.closed` | titres des sections fermées (tableau JSON) | `App.tsx` via `stored()` |
| `watchstore.alerts.seen` | horodatage (ms) de la dernière lecture des notifications | `App.tsx` (`Bell`) |
| `watchstore.sound` | `off` si le son est coupé | `lib/alerts.ts` |
| `watchstore.email` | dernier e-mail saisi à la connexion | `pages/Login.tsx` |

### Appels API par page

| Page | Lecture | Écriture | Rafraîchissement |
|---|---|---|---|
| Coquille (`App.tsx`) | `GET /v1/auth/me` | — | à la connexion |
| Login | — | `POST /v1/auth/login` | — |
| Vue d'ensemble | `GET /v1/dashboard/summary`, `GET /v1/dashboard/orders-hourly?day_offset=0` et `=1`, `GET /v1/inventory/low-stock`, GraphQL `products(first: 100)` (noms), `GET /v1/orders?limit=7`*, `GET /v1/logistics/warehouses/fill-rate`*, `GET /v1/platform/health`** | — | 15 s |
| Commandes | `GET /v1/orders?limit=100&status=…&from=…` | `PATCH /v1/orders/{order_id}/status` | après chaque action |
| Catalogue | GraphQL `products(filter: {search, category, status: ACTIVE}, first: 50)`, `product(productId)` | GraphQL `createProduct`, `updateProduct` | après enregistrement |
| Logistique | `GET /v1/logistics/warehouses/fill-rate` | — | 1 s (remplissage), 10 s (commandes) |
| Flux & orchestration | `GET /v1/platform/pipeline` | — | 5 s |
| Observabilité | `GET /v1/platform/health`, `GET /v1/logs/services`, `GET /v1/logs/search`, `GET /v1/audit?limit=50`, `GET /v1/audit/verify` | — | santé : 5 s |
| Outils | `GET /tools.json` (Nginx du front, pas d'API) | — | sondes : 15 s |
| Comptes & accès | `GET /v1/admin/users`, `/v1/admin/roles`, `/v1/admin/clients`, `/v1/admin/denials?limit=100` | `POST /v1/admin/users`, `POST /v1/admin/roles`, `PATCH`/`DELETE /v1/admin/users/{user_id}`, `POST /v1/admin/users/{user_id}/password` | après chaque action |
| Partagé (`lib/todo.ts`) | `GET /v1/dashboard/alerts`, `GET /v1/inventory/low-stock`, `GET /v1/logistics/warehouses/fill-rate`*, `GET /v1/orders?status=payment_failed` et `?status=pending` (depuis minuit)*, `GET /v1/platform/health`** | — | 20 s |
| Partagé (`lib/alerts.ts`) | `GET /v1/dashboard/alerts` puis SSE `GET /v1/dashboard/alerts/stream` | — | continu |

\* admin, analyst, logistics seulement. \*\* admin seulement.

### Types générés depuis les contrats

`npm run gen:api` (`scripts/gen-api.mjs`) lance `openapi-typescript` sur
`../contracts/openapi/{orders,inventory,payments,auth,dashboard,logs}.v1.yaml` et écrit
`src/api/generated/<service>.ts`. `src/api/client.ts` crée un client `openapi-fetch` par contrat, typé par
`paths` : chemin, paramètres et corps sont vérifiés par `tsc --noEmit` dans `npm run build`. Le contrat GraphQL
du catalogue (`contracts/graphql/catalog.v1.graphql`) n'est **pas** généré : les requêtes sont des chaînes
écrites à la main dans `Catalog.tsx`, `Overview.tsx` et `ProductForm.tsx`.

### Authentification JWT côté front (`src/lib/auth.ts`)

- `login()` : `POST /v1/auth/login {email, password}` → `access_token` (JWT RS256, 15 min), `refresh_token`,
  `expires_in`. `sub` et `roles` sont lus dans le payload du JWT (décodage base64url, **sans** vérification :
  Traefik (ForwardAuth vers `auth`), puis chaque service vérifient la signature).
- Session restaurée depuis `sessionStorage` : recharger la page dans le même onglet conserve la connexion ; fermer l'onglet efface la session. Le mot de passe n'est jamais stocké.
- `accessToken()` est appelé avant chaque requête (middleware `bearer` de `client.ts`, `gql()`, SSE) : si le jeton
  expire dans moins d'une minute, `POST /v1/auth/refresh {refresh_token}` (refresh à usage unique côté auth) ; un
  refus déconnecte.
- Erreurs de connexion : 429 → « Trop de tentatives » (limite de 5 essais par minute côté auth), autre code →
  « Identifiants invalides », réseau → « Service d'authentification injoignable ».
- Déconnexion (`App.tsx`) : `resetTodo()`, `resetAlerts()` (coupe le SSE) puis `logout()`.

### Flux SSE des alertes (`src/lib/sse.ts`, `src/lib/alerts.ts`)

`EventSource` ne permet pas d'envoyer l'en-tête `Authorization` : `subscribeAlerts()` utilise `fetch` en flux
(`TextDecoderStream`), découpe les événements sur les lignes vides et ne garde que la ligne `data: {json}`. Le
serveur (`data/dashboard-api/app/main.py`) interroge la table `alerts` (schéma `analytics`, écrite par les jobs
Spark Structured Streaming) chaque seconde, envoie `event: alert` pour chaque nouvelle ligne et un commentaire `: keep-alive`. En cas
de coupure, reconnexion au bout de 2 s.

`liveAlerts()` est un singleton (une seule connexion pour toute la console) : il charge d'abord l'historique
(`GET /v1/dashboard/alerts`, sans son), garde les 50 dernières alertes dédoublonnées sur `alert_id`, et pour
chaque alerte non `info` joue un son Web Audio (critique : double bip aigu ; attention : un bip ; au plus un son
toutes les 3 s) et affiche un toast 8 s. Le réglage du son est mémorisé dans `localStorage` (`watchstore.sound`).

### Règles d'affichage notables

- Montants en **centimes** dans les API, formatés en euros par `lib/format.ts`.
- Transitions de commande proposées par l'écran : `paid → preparing | cancelled`, `preparing → shipped |
  cancelled`, `shipped → delivered` (motif obligatoire pour annuler) ; le reste est piloté par la Saga d'orders.
- Badge de fraîcheur : données de plus de 120 s → avertissement (`Freshness.tsx`).
- Catalogue : repère « BAS » à 5 pièces ou moins (affichage seulement).
- Modification d'un produit : verrou optimiste `expectedVersion` (erreur `VERSION_CONFLICT`).

### Livraisons, tournée du livreur et erreurs

- **Livraisons** (`pages/Deliveries.tsx`, `/livraisons` ; admin et logistics, analyst en lecture) : commandes à confier
  (et livraisons en échec à réattribuer), choix du livreur, livraisons en cours, livreurs (création du compte et du
  profil, activation), dernières livraisons validées. L'onglet Commandes ne propose plus « expédiée » ni « livrée ».
- **Mes livraisons** (`pages/Courier.tsx`, `/mes-livraisons` ; rôle `courier`, page d'accueil du livreur) : tournée
  sur téléphone, itinéraire, appel du client, **validation avec le code du client** (essais restants affichés,
  verrouillage au 5e), signalement d'un échec avec motif. Un livreur ne charge ni alertes ni compteurs.
- **Erreurs** : `need()` (`api/client.ts`) transforme toute réponse en échec en `ApiProblem` lisible (message du
  service, sinon par statut HTTP) ; `components/ErrorState.tsx` (bloc avec Réessayer, ou bandeau) ; un onglet qui
  plante affiche un écran de secours relançable (ErrorBoundary du Shell) ; une adresse inconnue affiche « Écran
  introuvable » ; la connexion distingue serveur injoignable, service indisponible et identifiants invalides.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant B as Navigateur (SolidJS)
  participant T as Traefik
  participant A as auth
  participant D as dashboard
  participant S as autre service (/v1/...)
  B->>T: POST /v1/auth/login {email, password}
  T->>A: (rate-limit, sans jeton)
  A-->>B: access_token, refresh_token, expires_in
  B->>T: GET /v1/dashboard/summary (Bearer)
  T->>A: ForwardAuth /v1/auth/verify
  T->>D: requête + X-User-Sub / X-User-Roles
  D-->>B: JSON (KPI Spark, schéma analytics)
  B->>T: GET /v1/dashboard/alerts/stream (Bearer, fetch en flux)
  loop chaque seconde
    D-->>B: event: alert / data: {...}  ou  : keep-alive
  end
  Note over B: son + toast + journal des alertes
  B->>T: GET /v1/orders, GraphQL catalog... (jeton renouvelé 1 min avant expiration)
  T->>S: requête authentifiée
```

1. **Chargement** : Traefik envoie `/` à Nginx, qui sert `index.html` (et `index.html` pour toute route inconnue :
   routage côté navigateur) puis les fichiers `dist/assets/*` (cache 7 jours).
2. **Connexion** : `Login.tsx` → `lib/auth.ts` → session en mémoire.
3. **Pages** : chaque page appelle les clients de `src/api/client.ts` ; les données sont rangées dans des
   `createResource` SolidJS et rafraîchies par minuterie (5 à 20 s selon la page).
4. **Temps réel** : `lib/sse.ts` → `lib/alerts.ts` → toast (`App.tsx`) et journal (`Overview.tsx`).
5. **Compteurs** : `lib/todo.ts` → pastilles de la barre latérale et carte « À traiter ».
6. **Écriture** : changement de statut, comptes, fiches produit → l'API répond ; l'écran affiche le message
   (`apiError()`) et recharge la liste.

## 6. Démarrage et exécution

### Avec toute la pile (recommandé)

```bash
make up                      # socle : bases, gateway, 8 services (dont shop), front (image construite au premier lancement)
make up-stream               # + Kafka, Debezium, Spark Streaming : sans lui, ni KPI, ni alertes, ni audit
# puis http://localhost:8080 (GATEWAY_PORT)
make restart s=frontend      # reconstruit l'image et relance après une modification du front
make logs s=frontend         # logs Nginx du conteneur
```

Le service `frontend` ne publie aucun port : on y accède uniquement par la gateway. Il n'a pas de dépendance
de démarrage, mais l'écran n'a de données qu'avec `auth`, les services et (pour le temps réel) le profil `stream` ;
les pages Flux et Observabilité utilisent aussi les profils `stream` et `obs`.

### En développement local (Node 22)

```bash
cd frontend
npm install
npm run gen:api    # génère src/api/generated/ (nécessaire pour tsc et l'éditeur)
npm run dev        # http://localhost:5173, appels /v1 relayés vers la gateway (localhost:8080)
npm run build      # génère les types, vérifie avec tsc, construit
npm run lint       # tsc --noEmit seul (après gen:api)
npm run preview    # sert dist/ localement
npm test           # tests Vitest (src/lib/format.test.ts)
```

La pile Docker doit tourner (`make up`) pour que le proxy `/v1` réponde. En dev, `/tools.json` n'est pas servi
(page Outils sans ports).

### Image Docker

Voir la section 9, « Image Docker ».

### Variables d'environnement

| Variable | Rôle | Défaut (`.env.example`) |
|---|---|---|
| `NODE_VERSION` | Version de Node pour l'étape de build de l'image | `22` |
| `NGINX_VERSION` | Image Nginx finale | `1.27-alpine` |
| `GATEWAY_PORT` | Port de Traefik, donc adresse de la console | `8080` |
| `SWAGGER_PORT` | Port de Swagger UI, publié dans `/tools.json` | `8083` |
| `PGADMIN_PORT` | Port de pgAdmin (`/tools.json`) | `5050` |
| `MONGO_EXPRESS_PORT` | Port de Mongo Express (`/tools.json`) | `8081` |
| `MINIO_CONSOLE_PORT` | Port de la console MinIO (`/tools.json`) | `9001` |
| `TRAEFIK_DASHBOARD_PORT` | Port du tableau de bord Traefik (`/tools.json`) | `8085` |
| `GRAFANA_PORT` | Port de Grafana (`/tools.json`) | `3000` |
| `JAEGER_PORT` | Port de Jaeger (`/tools.json`) | `16686` |
| `SPARK_UI_PORT` | Port de l'interface Spark du driver de streaming (`/tools.json`) | `4040` |
| `FLUENT_BIT_PORT` | Entrée Forward de Fluent Bit (driver de logs) | `24224` |
| `DEMO_PASSWORD` | Mot de passe des comptes de démonstration créés par `seed-auth` (à saisir sur l'écran de connexion, qui ne liste plus ces comptes) | `CHANGE_ME` (remplacé par `make init`) |

Le code du front ne lit aucune variable `import.meta.env` : tout passe par des chemins relatifs.

### CI

Job `front` de `.github/workflows/ci.yml` (déclenché par `ui/console/**` ou les contrats) : Node 22,
`npm ci && npm run build`.

## 7. Exemples pratiques

```bash
# Ce que voit la page Outils
curl -s http://localhost:8080/tools.json
# {"swagger":"8083","pgadmin":"5050","mongo_express":"8081","minio":"9001","traefik":"8085","grafana":"3000","jaeger":"16686","spark":"4040"}

# Rejouer à la main ce que fait l'écran de connexion puis la Vue d'ensemble
TOKEN=$(curl -s -X POST http://localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"analyst@watchstore.local","password":"<DEMO_PASSWORD>"}' | jq -r .access_token)
curl -s http://localhost:8080/v1/dashboard/summary -H "Authorization: Bearer $TOKEN"
# {"orders_count":…, "revenue_cents":…, "avg_basket_cents":…, "payment_failures":…, "stockout_rate":…, "data_freshness_seconds":…, "previous":{…}}

# Le flux d'alertes tel que le lit lib/sse.ts (Ctrl+C pour arrêter)
curl -N http://localhost:8080/v1/dashboard/alerts/stream -H "Authorization: Bearer $TOKEN"
# : keep-alive
# event: alert
# data: {"alert_id": "...", "alert_type": "low_stock", "severity": "critical", "subject_id": "WS-...", "message": "...", "detected_at": "..."}

# Provoquer une alerte visible et sonore dans la console (profil stream lancé)
make demo-rupture

# Requête GraphQL du Catalogue
curl -s http://localhost:8080/v1/catalog/graphql -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"{ products(first: 3) { edges { node { productId name brand } } } }"}'

# Vérifier un changement de contrat côté front
cd frontend && npm run gen:api && npx tsc --noEmit
```

Quel fichier ouvrir pour… :

| Besoin | Fichier |
|---|---|
| Ajouter un onglet / changer les rôles d'un onglet | `src/App.tsx` (`SECTIONS` et `<Route>`) + une page dans `src/pages/` |
| Changer la gestion du jeton | `src/lib/auth.ts` |
| Changer le son ou le toast des alertes | `src/lib/alerts.ts` (et toast dans `src/App.tsx`) |
| Changer les pastilles « À traiter » | `src/lib/todo.ts` |
| Ajouter un client pour un nouveau contrat | `scripts/gen-api.mjs` + `src/api/client.ts` |
| Libellés de statuts / types d'alertes | `src/lib/format.ts` |
| Couleurs du thème (clair et sombre) | variables `:root` de `src/styles.css` |
| Mise en page : sidebar, en-tête, infobulles, page de connexion | `src/layout.css` |
| Logo, favicon, bouton clair/sombre | `src/components/Brand.tsx` + `public/favicon.svg` |
| Loaders, squelettes, aide « i » | `src/components/Loader.tsx` |
| Export CSV d'un tableau | `exportName` et `columns[].csv` de `src/components/DataTable.tsx` |
| Cloche de notifications | `Bell` dans `src/App.tsx` |
| Champs du formulaire produit | `src/components/ProductForm.tsx` |
| Ports de la page Outils | `ui/console/nginx.conf` + `compose.yaml` |

## 8. Guide de navigation et de maintenance

- **Nouvel onglet** : créer `src/pages/X.tsx` (export par défaut), l'importer en `lazy()` dans `App.tsx`, ajouter
  la `<Route>` et l'entrée de `SECTIONS` avec ses rôles (alignés sur `docs/security/rbac_matrix.md` et sur les
  `require_role` des services), puis éventuellement un style dans `styles.css`.
- **Contrat modifié** : `npm run build` échoue sur les usages devenus faux ; corriger les appels. Un nouveau
  service REST : ajouter son nom dans `scripts/gen-api.mjs` et un `make<Paths>("/v1")` dans `client.ts`.
- **Matrice des droits affichée** : `MATRIX` de `pages/Admin.tsx` est une copie manuelle de la matrice ; la mettre
  à jour en même temps.
- **Logs** : `make logs s=frontend` (accès Nginx) ou Grafana → Loki (`service="frontend"`). Les erreurs d'API
  se lisent dans les logs du service appelé (`trace_id` présent dans chaque erreur).
- **Erreurs fréquentes** :
  - `Cannot find module './generated/…'` à `tsc` → lancer `npm run gen:api` (le dossier n'est pas versionné).
  - Console vide, pastilles à 0, aucune alerte → profil `stream` non lancé (`make up-stream`).
  - Pages Flux / Observabilité vides → profils `stream` / `obs` arrêtés (`unavailable` affiché en haut de Flux).
  - Session perdue après fermeture de l'onglet : normal, les jetons sont conservés dans `sessionStorage`.
  - `npm run dev` : erreurs réseau sur `/v1` → la gateway n'écoute pas sur `localhost:8080`.
  - Modification non visible après `make up` : l'image n'est pas reconstruite, utiliser `make restart s=frontend`.
- **Changer le logo** : modifier le dessin à la fois dans `Logo` (`Brand.tsx`) et dans `public/favicon.svg`.
- **Nouvelle couleur** : l'ajouter dans les **trois** blocs de variables de `styles.css` (clair, sombre système,
  sombre forcé), sinon un des thèmes l'ignore.
- **Pièges** : le décodage du JWT côté front ne vérifie rien (affichage seulement) ; les comptes « du jour » de
  `lib/todo.ts` lisent au plus 100 commandes (maximum du contrat, sans total) et s'affichent « 100+ » quand
  l'API indique une page suivante (`next_cursor`) ; un menu ou un thème « bloqué » se réinitialise en vidant les
  clés `watchstore.*` du `localStorage` ; légendes écrites à la main à tenir à jour avec `data/spark-streaming/jobs` et
  `services/` : `API_SERVICES` (`Flow.tsx`), texte Spark Streaming de `Tools.tsx`, `ALERT_TYPE` (`lib/format.ts`,
  vérifié par `format.test.ts`).

## 9. Image Docker

`ui/console/Dockerfile` construit l'image `watchstore/frontend:dev` du conteneur `frontend` (`ui/console/compose.yaml`).
Ce conteneur est la route par défaut de Traefik (`PathPrefix(/)`, priorité 1) : le navigateur charge l'application sur
`http://localhost:8080`, puis appelle l'API `/v1/...` à la même adresse, sans CORS.

```mermaid
flowchart LR
  CON["contracts/ (OpenAPI, GraphQL)"] -->|"npm run gen:api"| BUILD["étape node : npm ci + npm run build"]
  FE["ui/console/ (SolidJS)"] --> BUILD
  PH["placeholder.html"] -.->|"si pas de package.json"| BUILD
  BUILD -->|"dist/"| NG["étape nginx<br/>nginx.conf (gabarit)"]
  NAV["Navigateur"] -->|"GET / :8080"| TR["Traefik"]
  TR -->|"route / priorité 1"| NG
  NG -->|"/tools.json : ports des consoles"| NAV
```

| Fichier | Rôle |
|---|---|
| `Dockerfile` | Étape `node:${NODE_VERSION}-alpine` : `contracts/` dans `/app/contracts`, `ui/console/` dans `/app/frontend`, `npm ci` (ou `npm install`) puis `npm run build` ; sans `package.json`, `placeholder.html` devient `dist/index.html`. Étape `nginx:${NGINX_VERSION}` : `nginx.conf` comme gabarit, `dist/` dans `/usr/share/nginx/html`, `HEALTHCHECK` wget |
| `nginx.conf` | Port 80 : `try_files $uri /index.html` (application monopage), `/tools.json` (`Cache-Control: no-store`), cache de 7 jours sur js, css, svg, png, woff2 |
| `placeholder.html` | Page d'attente servie tant que `package.json` n'existe pas |

- `npm run build` génère d'abord les types TypeScript depuis `contracts/` : un contrat qui casse le front fait échouer
  le build de l'image (et le job CI `front`).
- Gabarit Nginx : l'image officielle remplace au démarrage les `${VAR}` définies dans l'environnement (`$uri` reste
  intact). `ui/console/compose.yaml` fournit `SWAGGER_PORT`, `PGADMIN_PORT`, `MONGO_EXPRESS_PORT`,
  `MINIO_CONSOLE_PORT`, `TRAEFIK_DASHBOARD_PORT`, `GRAFANA_PORT`, `JAEGER_PORT` et `SPARK_UI_PORT`.

```bash
make build s=frontend && make restart s=frontend
curl -s http://localhost:8080/tools.json
# {"swagger":"8083","pgadmin":"5050","mongo_express":"8081","minio":"9001","traefik":"8085","grafana":"3000","jaeger":"16686","spark":"4040"}
```

Nouvelle console dans la page Outils : ajouter sa variable dans `ui/console/compose.yaml` et dans le JSON de
`nginx.conf`. Une variable absente de l'environnement reste écrite `${X}` dans `/tools.json`.

---
Liens : [README parent (ui/)](../README.md) · [public/](public/README.md) · [scripts/](scripts/README.md) · [src/](src/README.md) ·
[src/api/](src/api/README.md) · [src/components/](src/components/README.md) · [src/lib/](src/lib/README.md) ·
[src/pages/](src/pages/README.md)
