# ui/console/src : code de la console SolidJS

## 1. Présentation et rôle

`src/` contient tout le code exécuté dans le navigateur : point d'entrée, routeur et coquille de la console,
les deux feuilles de style (thème émeraude clair / sombre et structure de la mise en page), et les sous-dossiers
clients API, composants, services transverses et pages. C'est le seul
dossier compilé par `tsc` (`tsconfig.json` : `include: ["src"]`) et regroupé par Vite.

## 2. Positionnement dans l'architecture

```mermaid
flowchart TB
  H["index.html"] --> I["index.tsx"]
  I --> A["App.tsx<br/>Router · Layout · Shell"]
  I --> CSS["styles.css + layout.css"]
  I --> AT["lib/autotitle.ts"]
  A --> P["pages/"]
  A --> L["lib/ (auth, alerts, todo, format, theme)"]
  A --> CB["components/Brand.tsx"]
  P --> CO["components/"]
  P --> L
  P --> API["api/client.ts"]
  L --> API
  API -->|"HTTP /v1, GraphQL, SSE via Traefik"| S["services WatchStore"]
```

Entrant : `index.html` (Vite). Sortant : les services via la gateway (REST, GraphQL, SSE), `GET /tools.json`.

## 3. Structure détaillée

```
src/
├── index.tsx        point d'entrée
├── App.tsx          routeur, garde d'authentification, coquille
├── styles.css       thème émeraude clair / sombre (variables) et styles des écrans
├── layout.css       structure : sidebar, en-tête, popovers, infobulles, loaders, connexion
├── api/             clients typés (+ generated/, généré)
├── components/      composants réutilisables
├── lib/             session, SSE, alertes, compteurs, formats
└── pages/           un écran par onglet + Login
```

| Fichier / dossier | Rôle |
|---|---|
| `index.tsx` | **Point d'entrée** : importe `styles.css` puis `layout.css`, monte `<App />` dans `#root`, puis lance `startAutoTitles()` (`lib/autotitle.ts`). |
| `App.tsx` | Routes (`/`, `/commandes`, `/catalogue`, `/logistique`, `/flux`, `/observabilite`, `/outils`, `/admin`, `*` → `/`), pages en `lazy()`. `Layout` : `Login` sans session, sinon `Shell` : barre latérale `SECTIONS` filtrée par rôle (accordéon, rail replié, tiroir mobile, pastilles avec explication `badgeHelp`, pied avec déconnexion), en-tête (fil d'Ariane, palette Ctrl/⌘ + K, LIVE, horloge, son, `ThemeButton`, cloche `Bell`, menu de compte `GET /v1/auth/me`, barre de progression de route), toast d'alerte. |
| `styles.css` | Thème vert émeraude : variables `:root` (clair), redéfinies pour le sombre sous `@media (prefers-color-scheme: dark)` (si pas de `data-theme="light"`) et sous `:root[data-theme="dark"]` ; polices `--sans` (DM Sans) et `--mono` ; sections par écran, tableaux, chargements. |
| `layout.css` | Chargé **après** `styles.css` (mêmes variables) : sidebar collante (`--sb-w` 248 px, rail `--sb-rail` 72 px), tiroir mobile et fond, en-tête collé, popovers (notifications, compte), infobulles `data-tip` (`.tip-below`, `.tip-right`, `.tip-left`), sections titrées de la Vue d'ensemble, en-tête collé et export des tableaux, squelettes de listes, carte de connexion. |
| [`api/`](api/README.md) | Clients `openapi-fetch` et `gql()`. |
| [`components/`](components/README.md) | `Brand` (Logo, ThemeButton), `DataTable` et compagnons, `Freshness`, `Loader` (Spinner, squelettes, Empty, Hint), `ProductForm`, `RoleGuard`. |
| [`lib/`](lib/README.md) | `auth`, `sse`, `alerts`, `todo`, `format`, `theme` (+ `stored`), `autotitle`. |
| [`pages/`](pages/README.md) | `Overview`, `Orders`, `Catalog`, `Logistics`, `Flow`, `Observability`, `Tools`, `Admin`, `Login`. |

## 4. Fonctionnement technique et fonctionnel

- **Réactivité SolidJS** : signaux (`createSignal`), données distantes (`createResource`) ; seul le texte qui
  change est mis à jour (ADR-017).
- **Garde d'authentification** : `Layout` affiche `Login` tant que `session()` (lib/auth) est vide.
- **Navigation par rôle** : `SECTIONS` associe chaque onglet à ses rôles et à un compteur `todo()` éventuel
  (critique, paiements refusés, stock bas, services dégradés). Filtrage d'affichage uniquement (API → 403).
- **Palette** « Aller à… » : Ctrl/⌘ + K, flèches, Entrée, Échap.
- **Barre latérale** : accordéon (`isOpen` : une section reste ouverte si elle contient la page affichée), rail
  replié (`rail`), tiroir mobile (`drawer`, fermé par Échap, par le fond ou en suivant un lien) ; les choix
  rail / sections fermées sont mémorisés par `stored()` (`lib/theme.ts`).
- **Notifications** (`Bell`) : alertes de `liveAlerts()` hors `info`, non lues = détectées après
  `watchstore.alerts.seen` ; fermer la cloche ou « Tout marquer lu » met cette date à maintenant.
- **Thème** : `ThemeButton` (`components/Brand.tsx`) → `toggleTheme()` → `<html data-theme>` ; toutes les couleurs
  passent par les variables CSS, aucun composant ne code une couleur de thème.
- **Infobulles** : `data-tip` (CSS de `layout.css`), `Hint` (« i »), et `title` posé automatiquement par
  `lib/autotitle.ts` sur tout élément interactif resté muet.
- **Déconnexion** : `resetTodo()`, `resetAlerts()` (ferme le SSE), `logout()`.

## 5. Flux de données et interactions

`index.html` → `index.tsx` → `App` ; après connexion, `Shell` démarre `todo()` (requêtes toutes les 20 s) et
`liveAlerts()` (historique + SSE) ; chaque page charge ses données par `api/client.ts` et se rafraîchit par
minuterie. Les alertes reçues remontent en toast dans `Shell` et dans le journal de la Vue d'ensemble.

## 6. Démarrage et exécution

```bash
cd frontend && npm install && npm run gen:api
npm run dev            # http://localhost:5173 (pile lancée : make up)
npx tsc --noEmit       # vérification des types
```

Aucune variable d'environnement lue par `src/` (chemins relatifs uniquement). Voir le [README parent](../README.md).

## 7. Exemples pratiques

- Ajouter un onglet « Retours » réservé à `logistics` : créer `pages/Returns.tsx`, puis dans `App.tsx`
  `const Returns = lazy(() => import("./pages/Returns"));`, `<Route path="/retours" component={Returns} />` et une
  entrée `{ path: "/retours", label: "Retours", icon: …, roles: ["admin", "logistics"] }` dans `SECTIONS`.
- Ouvrir la palette : Ctrl + K, taper « obs », Entrée → `/observabilite`.

## 8. Guide de navigation et de maintenance

| Pour… | Ouvrir |
|---|---|
| Routes, menu, rôles des onglets, en-tête | `App.tsx` |
| Couleurs du thème clair / sombre, styles d'un écran | `styles.css` (les trois blocs de variables) |
| Sidebar, en-tête, popovers, infobulles, page de connexion | `layout.css` |
| Cloche de notifications, accordéon, rail, tiroir | `App.tsx` (`Bell`, `Shell`) |
| Appels réseau | `api/client.ts` |
| Comportement d'un écran | `pages/<Écran>.tsx` |

Pièges : `noUncheckedIndexedAccess` est actif (accès indexés potentiellement `undefined`) ; une route ajoutée
sans entrée `SECTIONS` est accessible mais invisible dans le menu ; `layout.css` étant importé après `styles.css`,
une règle de même spécificité qui y figure l'emporte (chercher dans les deux fichiers avant de modifier un style) ;
une variable de couleur ajoutée dans un seul des trois blocs de `styles.css` manque dans l'un des thèmes.

---
Liens : [README parent](../README.md) · [public/](../public/README.md) · [api/](api/README.md) · [components/](components/README.md) ·
[lib/](lib/README.md) · [pages/](pages/README.md)
