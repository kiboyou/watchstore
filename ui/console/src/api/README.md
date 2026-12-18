# ui/console/src/api : clients HTTP typés et GraphQL

## 1. Présentation et rôle

Couche d'accès réseau du front. `client.ts` expose un client `openapi-fetch` par contrat REST, typé par les
fichiers générés depuis `contracts/openapi`, plus `gql()` pour le catalogue (GraphQL) et `apiError()` pour
afficher les erreurs. Toutes les requêtes portent le jeton JWT de la session.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  P["pages/, lib/, components/"] --> C["client.ts"]
  G["generated/*.ts (types paths)"] -.->|"import type"| C
  AU["lib/auth.ts accessToken()"] --> C
  C -->|"REST /v1 + Bearer"| T["Traefik"]
  C -->|"POST /v1/catalog/graphql + Bearer"| T
  T --> S["auth · orders · inventory · dashboard · logs · catalog"]
```

Entrant : pages (`Overview`, `Orders`, `Catalog`, `Logistics`, `Flow`, `Observability`, `Admin`), `lib/alerts.ts`,
`lib/todo.ts`, `components/ProductForm.tsx`, `App.tsx`. Sortant : la gateway en HTTP.

## 3. Structure détaillée

```
api/
├── client.ts
└── generated/         GÉNÉRÉ par scripts/gen-api.mjs, ignoré par git
    ├── auth.ts  dashboard.ts  inventory.ts  logs.ts  orders.ts  payments.ts
```

| Fichier | Rôle |
|---|---|
| `client.ts` | `ordersApi`, `inventoryApi`, `dashboardApi`, `logsApi`, `authApi` (base `/v1`), middleware `bearer`, `apiError()`, `gql()`. |
| `generated/<service>.ts` | **Fichiers générés** par `openapi-typescript` (exporte `paths`, `components`, `operations`). Ne pas modifier. `payments.ts` n'est utilisé par aucun client. |

## 4. Fonctionnement technique et fonctionnel

- `make<P>(base)` crée un client `createClient<P>({ baseUrl: "/v1" })` et lui ajoute le middleware `bearer`, qui
  appelle `accessToken()` (renouvellement automatique une minute avant expiration) et pose
  `Authorization: Bearer <jeton>`.
- Les chemins des contrats sont relatifs à `/v1` (ex. `ordersApi.GET("/orders")` → `GET /v1/orders`) ; Traefik
  route selon le préfixe.
- Les réponses sont `{ data, error }` : les pages testent `r.error` et l'affichent avec `apiError()`, qui lit le
  `message` du format commun `{code, message, trace_id}`.
- `gql(query, variables)` : `POST /v1/catalog/graphql` avec le même jeton ; si `errors` est non vide, lève une
  `Error` dont le message concatène les messages (ex. `FORBIDDEN`, `VERSION_CONFLICT`). Les types de résultat sont
  fournis à la main par l'appelant (`gql<T>`).
- Plusieurs écrans forcent des types (`as unknown as …`, `as never`) quand le contrat est moins précis que l'usage.

## 5. Flux de données et interactions

Page → `xxxApi.GET/POST/PATCH/DELETE(chemin, { params, body })` → middleware `bearer` → `fetch` → Traefik
(ForwardAuth vers auth) → service → JSON typé → `createResource` de la page.

## 6. Démarrage et exécution

`npm run gen:api` doit avoir été lancé pour que `client.ts` compile (`tsc`). Aucune variable d'environnement.

## 7. Exemples pratiques

```ts
import { ordersApi, apiError, gql } from "../api/client";

const r = await ordersApi.GET("/orders", { params: { query: { limit: 10 } } });
if (r.error) console.error(apiError(r.error)); else console.log(r.data?.items);

await ordersApi.PATCH("/orders/{order_id}/status", {
  params: { path: { order_id: "…uuid…" } }, body: { to_status: "preparing" } });

const d = await gql<{ products: { edges: { node: { productId: string } }[] } }>(
  "query { products(first: 5) { edges { node { productId } } } }");
```

## 8. Guide de navigation et de maintenance

- Nouveau service REST : l'ajouter à `scripts/gen-api.mjs`, puis `export const xApi = make<XPaths>("/v1");`.
- Changer la façon d'authentifier les appels : middleware `bearer` ici, logique du jeton dans `lib/auth.ts`.
- Erreur `Cannot find module './generated/orders'` : lancer `npm run gen:api`.
- Une 401 répétée : refresh refusé → `logout()` ; vérifier `make logs s=auth`.

---
Liens : [README parent](../README.md)
