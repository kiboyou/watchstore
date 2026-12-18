# ui/storefront/src/pages/ : une page par route de la boutique

## 1. Présentation et rôle

Chaque fichier est le composant d'une route déclarée dans `../App.tsx`. Les pages lisent l'API shop par `../api.ts`,
l'état partagé par `../store.ts` et affichent les produits avec `../ProductCard.tsx` et `../WatchArt.tsx`.
`Home` est importée directement ; les autres sont chargées à la demande (`lazy`), ce qui allège le premier affichage.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  APP["App.tsx (Router)"] --> HOME["Home /"]
  APP --> LIST["Listing /montres/:category?"]
  APP --> PROD["Product /montre/:id"]
  APP --> CO["Checkout /commande"]
  APP --> CONF["Confirmation /confirmation/:ref"]
  APP --> ACC["Account /compte"]
  APP --> TRK["Track /suivi"]
  APP --> AST["AssistantPage /assistant"]
  HOME & LIST & PROD -->|"GET /api/products[/id]"| API["api.ts -> shop"]
  CO -->|"GET /api/config, POST /api/checkout, POST /api/account/register"| API
  ACC -->|"/api/account/*"| API
  TRK -->|"GET /api/orders/lookup"| API
  CO --> PAY["payment.ts"]
  PROD & CO --> STORE["store.ts"]
```

## 3. Structure détaillée

```
pages/
├── README.md
├── Home.tsx
├── Listing.tsx
├── Product.tsx
├── Checkout.tsx
├── Confirmation.tsx
├── Account.tsx
├── Track.tsx
└── AssistantPage.tsx
```

| Fichier | Route | Rôle | Appels API |
|---|---|---|---|
| `Home.tsx` | `/` | Visuel de la première nouveauté, 4 univers, 8 nouveautés, engagements | `GET /api/products?sort=nouveautes` |
| `Listing.tsx` | `/montres/:category?` | Liste filtrée par catégorie, recherche `?q=`, tri `?tri=`, puces de catégorie, compteur | `GET /api/products?category=&search=&sort=` |
| `Product.tsx` | `/montre/:id` | Galerie (vues `main` / `dial`), prix et remise, disponibilité, quantité, ajout au panier, accordéons, « Vous aimerez aussi » | `GET /api/products/{id}`, `GET /api/products?category=` |
| `Checkout.tsx` | `/commande` | Coordonnées, création de compte facultative, carte (simulation ou Stripe), récapitulatif, paiement idempotent | `GET /api/config`, `POST /api/account/register`, `POST /api/checkout` |
| `Confirmation.tsx` | `/confirmation/:ref?email=` | Remerciement, référence, lien de suivi, invitation à créer un compte | aucun |
| `Account.tsx` | `/compte` | Connexion / création (`Auth`) ou historique des commandes (`Dashboard`), déconnexion ; `?retour=commande` | `POST /api/account/login`, `/register`, `/logout`, `GET /api/account/orders` |
| `Track.tsx` | `/suivi?email=&ref=` | Suivi sans compte : statut, frise des étapes, lignes, total | `GET /api/orders/lookup` |
| `AssistantPage.tsx` | `/assistant` | Assistante en plein écran (même conversation que la bulle) : ce qu'elle sait faire, `ChatPanel` | `GET /api/assistant/status`, `POST /api/assistant/chat` |

Tous les fichiers exportent leur composant par défaut (`export default`), condition du chargement `lazy`.

## 4. Fonctionnement technique et fonctionnel

- **Disponibilité** (`Product`) : `available` ≤ 0 → « Rupture de stock » et bouton désactivé ; ≤ 3 → « Plus que n en
  stock » ; sinon « En stock, expédiée sous 48 h ». La quantité est bornée par min(10, stock).
- **Validation** (`Checkout`) : e-mail, prénom, nom ; mot de passe ≥ 10 caractères si création de compte ; en
  simulation, numéro (Luhn), expiration (MM/AA future), cryptogramme (3 ou 4 chiffres, jamais transmis), titulaire.
  Les erreurs s'affichent après la première tentative.
- **Idempotence** (`Checkout`) : `checkout_id` en `sessionStorage` (`watchstore.checkout_id`) ; nouvelle clé après
  succès ou réponse 402, 403, 409, 422 ; même clé conservée après une panne réseau ou une 5xx.
- **Création de compte pendant le paiement** : `register` avant `checkout` ; un `EMAIL_TAKEN` est ignoré (la commande
  sera rattachée au même client par l'e-mail).
- **Historique** (`Account`) : toutes les commandes passées avec l'e-mail du compte, y compris en invité avant la
  création du compte.
- **Suivi** (`Track`) : frise `paid` → `preparing` → `shipped` → `delivered` ; les statuts hors frise (`pending`,
  `payment_failed`, `cancelled`) n'affichent que le badge. Recherche automatique si l'URL contient l'e-mail et la référence.

## 5. Flux de données et interactions

```mermaid
flowchart LR
  L["Listing / Home"] -->|"clic vignette"| P["Product"]
  P -->|"store.add"| CART["panier (App.tsx)"]
  CART -->|"Commander"| C["Checkout"]
  C -->|"201"| CF["Confirmation"]
  C -->|"Connectez-vous"| A["Account ?retour=commande"]
  A -->|"connecté"| C
  CF -->|"Suivre ma commande"| T["Track"]
  A -->|"Suivre"| T
```

## 6. Démarrage et exécution

Pages compilées avec le reste de `src/` : `npm run dev` (port 5174) pour le développement, `docker compose up -d
--build storefront` pour l'image. Aucune variable propre aux pages.

## 7. Exemples pratiques

| Adresse | Résultat |
|---|---|
| `http://localhost:8090/montres/connectee?tri=prix-croissant` | Montres connectées, prix croissant |
| `http://localhost:8090/montres?q=acier` | Recherche « acier » dans toutes les catégories |
| `http://localhost:8090/montre/WS-000001` | Fiche de la référence WS-000001 |
| `http://localhost:8090/suivi?email=alice@example.com&ref=WS-2026-000123` | Suivi lancé automatiquement |
| `http://localhost:8090/compte?retour=commande` | Connexion puis retour au paiement |

| Pour… | Ouvrir |
|---|---|
| Changer le texte des seuils de stock | `Product.tsx` (`stockLabel`) |
| Ajouter un pays de livraison | `Checkout.tsx` (`COUNTRIES` ; le code doit faire 2 lettres majuscules, règle de shop) |
| Changer les étapes du suivi | `Track.tsx` (`STEPS`) et `../format.ts` (`ORDER_STATUS`) |
| Changer les tris proposés | `Listing.tsx` (`SORTS`) et `SORTS` de `services/shop-service/app/main.py` |

## 8. Guide de navigation et de maintenance

- Nouvelle page : fichier ici avec `export default`, puis `lazy(() => import("./pages/X"))` et `<Route>` dans `App.tsx`.
- Les clés de tri et de catégorie doivent rester identiques entre `Listing.tsx`, `format.ts` et shop.
- Les messages d'erreur viennent du serveur : les modifier dans `services/shop-service/app/main.py`, pas ici.
- Piège : `Checkout.tsx` garde l'élément Stripe dans `(stripeBox as any).__card` ; il est détruit au démontage de la page.

---
Liens : [README parent (ui/storefront/src)](../README.md) · [ui/storefront/](../../README.md)
