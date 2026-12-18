# ui/storefront/src/ : code de la boutique (SolidJS)

## 1. Présentation et rôle

Code TypeScript / TSX de la boutique, compilé par Vite. Ce dossier contient le point d'entrée, la mise en page commune,
la couche d'accès à l'API shop, l'état partagé (panier, compte), la logique de carte bancaire, les composants visuels
réutilisés et la feuille de style ; les pages sont dans [`pages/`](pages/README.md).

## 2. Positionnement dans l'architecture

```mermaid
flowchart TB
  HTML["index.html"] --> IDX["index.tsx"]
  IDX --> APP["App.tsx<br/>Router + Layout + CartDrawer"]
  IDX --> CSS["styles.css"]
  APP --> PAGES["pages/*.tsx"]
  APP --> STORE["store.ts<br/>panier, compte, toast"]
  PAGES --> API["api.ts"]
  PAGES --> STORE
  PAGES --> PAY["payment.ts<br/>Luhn, empreinte, Stripe.js"]
  PAGES --> UI["ProductCard.tsx, WatchArt.tsx, icons.tsx"]
  PAGES --> FMT["format.ts"]
  STORE --> API
  API -->|"fetch /api/... (cookie)"| SHOP["Nginx -> services/shop-service"]
  PAY -->|"script https://js.stripe.com/v3/"| STRIPE["Stripe (mode test)"]
```

Dépendances sortantes : uniquement `/api/...` (même origine) et, en mode Stripe, `js.stripe.com`. Aucune dépendance
vers `contracts/` ni vers la console `ui/console/`.

## 3. Structure détaillée

```
src/
├── README.md
├── index.tsx         point d'entrée : monte <App /> dans #root
├── App.tsx           routes, en-tête, pied de page, panier latéral, notification
├── api.ts            appels /api/... et types (Product, Account, OrderSummary, ApiError)
├── store.ts          état partagé : panier (localStorage), compte, tiroir, toast
├── payment.ts        carte : Luhn, expiration, mise en forme, empreinte SHA-256, chargement de Stripe.js
├── format.ts         euros, dates, catégories, statuts de commande, libellés des caractéristiques
├── icons.tsx         icônes au trait et logo
├── ProductCard.tsx   vignette produit et vignettes fantômes
├── WatchArt.tsx      photo du catalogue ou illustration SVG générée
├── styles.css        feuille de style unique (thème clair, émeraude)
└── pages/            une page par route
```

| Fichier | Rôle |
|---|---|
| `index.tsx` | **Point d'entrée** : importe `styles.css`, `render(<App />)`. |
| `App.tsx` | `Router` (routes `/`, `/montres/:category?`, `/montre/:id`, `/commande`, `/confirmation/:ref`, `/compte`, `/suivi`, `/assistant`, sinon redirection vers `/`) ; `Layout` (bandeau, navigation par catégorie, recherche → `/montres?q=`, compte, panier avec compteur, pied de page, bulle de l'assistante) ; `CartDrawer` (quantités 1 à 10, sous-total, « Commander »). Pages chargées à la demande sauf l'accueil. |
| `api.ts` | `call()` : préfixe `/api`, JSON, `credentials: same-origin` ; erreurs converties en `ApiError(status, code, message)` (0 `NETWORK` si le réseau échoue). Objet `api` : `config`, `products`, `product`, `checkout`, `lookup`, `me`, `register`, `login`, `logout`, `myOrders`. |
| `store.ts` | `createRoot` unique : `cart` (clé `watchstore.cart`), `add` (10 exemplaires, 20 lignes au plus, ouvre le panier), `setQty`, `remove`, `clear`, `count`, `total` ; `account` (ressource `api.me()`), `setAccount` ; `drawer` ; `notify` (3,2 s). |
| `payment.ts` | `luhn`, `expiryOk` (MM/AA non dépassé), `formatCard`, `formatExpiry`, `fingerprint` (SHA-256 de `watchstore:<chiffres>`), `loadStripe` (une seule insertion du script). |
| `format.ts` | `euros`, `date` (fr-FR) ; `CATEGORIES` (id d'URL ↔ valeur API `AUTOMATIQUE`, `QUARTZ`, `CONNECTEE`, `BRACELET`) ; `ORDER_STATUS` (libellés des statuts d'Orders) ; `ATTR_LABELS`, `attrList` (caractéristiques GraphQL). |
| `icons.tsx` | `Icon`, tracés `I` (search, user, bag, close, menu, truck, shield, back, plus, minus ; chat, send, stop, spark, expand, trash pour l'assistante), `Logo`. |
| `chat.ts` | État partagé de l'assistante (bulle et page) : conversation dans `sessionStorage` (`watchstore.assistant`), `status` (`GET /api/assistant/status`, « off » si le profil `assistant` ne tourne pas), `ask` (`POST /api/assistant/chat`, Server-Sent Events lus au fil de l'eau), `stop`, `clear`. |
| `Assistant.tsx` | `ChatPanel` (conversation, suggestions, saisie, sources cliquables, texte rendu sans `innerHTML`) et `AssistantBubble` (bulle flottante, fenêtre de discussion, plein écran sur mobile). |
| `ProductCard.tsx` | `ProductCard` (lien vers la fiche, prix barré et remise en promotion) ; `CardSkeletons`. |
| `WatchArt.tsx` | `WatchVisual` : image `MAIN` / `DIAL` du catalogue, ou illustration `Classic`, `Smart` ou `Strap` dont les couleurs dérivent de la référence (hachage de `productId`). |
| `styles.css` | Variables `:root`, polices Cormorant Garamond / DM Sans, mise en page responsive, `prefers-reduced-motion`. |
| `pages/` | Voir [pages/README.md](pages/README.md). |

Aucun fichier généré dans ce dossier.

## 4. Fonctionnement technique et fonctionnel

- **Réactivité SolidJS** : signaux (`createSignal`) et ressources (`createResource`) ; `store` est créé une fois par
  `createRoot` et importé partout (pas de contexte).
- **Erreurs** : `api.ts` remonte le `message` français construit par shop ; les pages l'affichent tel quel
  (`<p class="alert">`).
- **Panier** : le prix unitaire est copié au moment de l'ajout ; il n'est qu'indicatif, la Saga d'Orders reprend le
  prix courant du Catalogue à la commande. Le panier survit au rechargement (`localStorage`), pas au changement de
  navigateur.
- **Session** : cookie HttpOnly posé par shop, invisible en JavaScript ; `store.account` reflète `GET /api/account/me`.
- **Carte** : en simulation, le numéro complet ne quitte jamais le navigateur (seuls `card_last4` et l'empreinte) ; en
  mode Stripe, seul l'identifiant `pm_...` part.

## 5. Flux de données et interactions

1. `index.tsx` monte `App` ; `store.ts` lit le panier local et appelle `GET /api/account/me`.
2. Une page appelle `api.*` → `fetch('/api/...')` → Nginx → shop → services internes.
3. Les réponses alimentent les ressources ; `ProductCard` et `WatchVisual` affichent les produits.
4. Le paiement (`pages/Checkout.tsx`) combine `store` (lignes), `payment.ts` (carte) et `api.checkout`, puis vide le
   panier et navigue vers la confirmation.

## 6. Démarrage et exécution

```bash
cd storefront && npm ci
npm run dev        # http://localhost:5174, /api relayé vers le conteneur storefront (localhost:8090)
npm run lint       # tsc --noEmit
npm run build      # tsc --noEmit && vite build -> dist/
```

Aucune variable d'environnement côté navigateur : le mode de paiement et la clé publique Stripe arrivent par
`GET /api/config`.

## 7. Exemples pratiques

```ts
// Ajouter un appel : dans api.ts, puis l'utiliser dans une page
export const api = { /* ... */ wishlist: () => call<{ items: Product[] }>("/account/wishlist") };
const [list] = createResource(() => api.wishlist());
```

| Pour… | Ouvrir |
|---|---|
| Ajouter une route | `App.tsx` (+ la page dans `pages/`) |
| Changer le comportement du panier (bornes, persistance) | `store.ts` (et `Line` / `Checkout` dans `services/shop-service/app/main.py`) |
| Changer la validation de carte | `payment.ts` |
| Ajouter une catégorie ou un libellé de statut | `format.ts` |
| Changer l'illustration de secours | `WatchArt.tsx` |

## 8. Guide de navigation et de maintenance

- Garder les bornes alignées avec shop : 10 exemplaires par ligne, 20 lignes, `product_id` au format `WS-000000`.
- `tsconfig.json` active `noUncheckedIndexedAccess` : un accès `tableau[i]` est `T | undefined` (d'où les `!`).
- Un nouveau domaine tiers (script, image, police) doit être ajouté à la CSP de `ui/storefront/default.conf.template`,
  sinon le navigateur le bloque.
- Logs : erreurs JavaScript dans la console du navigateur ; erreurs d'API dans `make logs s=shop`.

---
Liens : [README parent (storefront)](../README.md) · [pages/](pages/README.md)
