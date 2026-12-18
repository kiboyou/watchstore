# ui/console/src/components : composants réutilisables

## 1. Présentation et rôle

Briques d'interface partagées par plusieurs écrans : l'identité visuelle (logo et bascule clair / sombre), le
tableau générique de la console (`DataTable` et ses compagnons, avec export CSV), les indicateurs de chargement et
l'aide « i », le badge de fraîcheur des données temps réel, le formulaire produit du catalogue et la garde
d'affichage par rôle. Seul `ProductForm` fait des appels réseau (GraphQL).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  subgraph pages
    O["Orders"]; AD["Admin"]; F["Flow"]; OB["Observability"]; OV["Overview"]; CA["Catalog"]
  end
  O & AD & F & OB --> DT["DataTable.tsx"]
  APP["App.tsx"] & LG["Login"] --> BR["Brand.tsx<br/>Logo · ThemeButton"]
  BR --> TH["lib/theme.ts"]
  O & AD & F & OB & OV & CA & LG --> LD["Loader.tsx<br/>Spinner · squelettes · Empty · Hint"]
  OV --> FR["Freshness.tsx"]
  OV & CA --> RG["RoleGuard.tsx"]
  CA --> PF["ProductForm.tsx"]
  PF --> LD
  RG --> AU["lib/auth.ts hasRole()"]
  PF -->|"gql() POST /v1/catalog/graphql"| CAT["service catalog (PHP)"]
```

## 3. Structure détaillée

```
components/
├── Brand.tsx
├── DataTable.tsx
├── Freshness.tsx
├── Loader.tsx
├── ProductForm.tsx
└── RoleGuard.tsx
```

| Fichier | Rôle |
|---|---|
| `Brand.tsx` | `Logo` (montre stylisée en SVG sur dégradé émeraude, même dessin que `public/favicon.svg`, taille 30 px par défaut) et `ThemeButton` (soleil / lune, appelle `toggleTheme()` de `lib/theme.ts`). Utilisés par `App.tsx` et `pages/Login.tsx`. |
| `DataTable.tsx` | `DataTable<T>` (filtres, recherche, tri, pagination, actions par ligne, aide par colonne, lignes fantômes au chargement, export CSV), `Select`, `Person`, `Pill`, `ICON`, `IconAction`. Aucun appel réseau. |
| `Loader.tsx` | `pending()` (premier chargement d'une ressource), `Spinner`, `Loading`, `SkeletonList`, `SkeletonCards`, `Empty` (loader puis message vide), `Hint` (« i » avec explication au survol / focus). |
| `Freshness.tsx` | Badge « données d'il y a N s », avertissement au-delà de 120 s, « aucune donnée » si `null`. |
| `ProductForm.tsx` | Création (`createProduct`) / modification (`product` puis `updateProduct` avec `expectedVersion`) d'une montre. |
| `RoleGuard.tsx` | Affiche ses enfants si la session a l'un des rôles, sinon `fallback`. |

## 4. Fonctionnement technique et fonctionnel

- **DataTable** : les lignes sont fournies déjà chargées (`rows`) ; `searchText(row)` active la recherche,
  `columns[].sort` rend une colonne triable (premier clic : décroissant), `pageSizes` défaut `[10, 25, 50]`,
  `rowClass`, `actions`, `empty`, `loading`. Tout est calculé dans le navigateur (`createMemo`).
  - `columns[].help` : « i » dans l'en-tête avec l'explication en infobulle.
  - `loading` sans ligne : 5 lignes fantômes (`dt-skeleton`) au lieu du message vide ; la carte reçoit `busy` et
    `aria-busy`.
  - `exportName` : bouton « Exporter » qui télécharge les lignes **filtrées** (toutes les pages) en
    `<exportName>-AAAA-MM-JJ.csv` ; seules les colonnes ayant `csv(row)` sont exportées, séparateur `;`, valeurs
    contenant `"`, `;` ou un saut de ligne entre guillemets, BOM UTF-8 et fins de ligne CRLF (ouverture directe
    dans Excel en français). Fichiers produits aujourd'hui : `commandes`, `comptes`, `comptes-techniques`,
    `acces-refuses`, `sante-services`, `audit`.
- **Brand** : `Logo` crée un identifiant de dégradé unique par instance (`logo-g0`, `logo-g1`…) pour que deux logos
  sur la même page ne se marchent pas dessus ; `ThemeButton` accepte une classe (`auth-theme` sur la connexion,
  `icon` par défaut) et affiche l'icône du thème vers lequel on bascule.
- **Loader** : `pending(r)` vaut vrai seulement tant que la ressource n'a **jamais** répondu (`state === "pending"`) :
  les rafraîchissements par minuterie gardent l'ancienne valeur affichée, sans clignotement. `Empty` affiche
  `SkeletonList` tant que `loading` est vrai, puis son contenu. `Hint` pose `data-tip` et `aria-label` ;
  l'infobulle est en CSS (`layout.css`), option `below` pour l'afficher sous l'icône.
- **Pill** : tons `ok | warn | bad | info | muted`, chacun avec une icône SVG.
- **Freshness** : `seconds` = `data_freshness_seconds` de `GET /v1/dashboard/summary` ; > 120 s = classe `warn`.
- **ProductForm** :
  - champs d'attributs par catégorie (`FIELDS` : AUTOMATIQUE, QUARTZ, CONNECTEE, BRACELET), reflet manuel de
    `contracts/catalog/attribute_templates.json` ; types `text`, `number`, `list` (séparée par des virgules) ;
  - prix saisi en euros, envoyé en `priceCents` ; création avec `launchDate` = maintenant et
    `initialStock: [{ warehouseId: "WH-REI", quantity }]` ;
  - modification : la catégorie n'est pas modifiable, `expectedVersion` = version lue (verrou optimiste) ;
  - erreurs GraphQL affichées telles quelles (`VALIDATION_FAILED`, `VERSION_CONFLICT`, `FORBIDDEN`) ;
  - aides `Hint` sur Catégorie, SKU, Stock initial et Prix (la Saga relit le prix au moment de la commande).
- **RoleGuard** : `hasRole(...roles)` ; confort uniquement, l'API refuse de toute façon.

## 5. Flux de données et interactions

`Catalog.tsx` ouvre `ProductForm` (`productId` = `null` pour créer) → mutation GraphQL → `onDone()` → la page
recharge sa liste. Les autres composants reçoivent leurs données par props et ne remontent que des événements
(`onClick`, `onChange`).

## 6. Démarrage et exécution

Pas d'exécution autonome : composants importés par les pages. Vérification : `cd frontend && npx tsc --noEmit`.

## 7. Exemples pratiques

```tsx
<DataTable
  rows={orders()} rowKey={(o) => o.order_id}
  searchText={(o) => `${o.order_ref} ${o.customer_name}`}
  defaultSort={{ key: "date", dir: "desc" }}
  columns={[{ key: "date", label: "Date", sort: (a, b) => a.created_at.localeCompare(b.created_at), render: (o) => o.created_at }]}
  actions={(o) => <IconAction icon={ICON.truck} label="Marquer expédiée" onClick={() => ship(o)} />} />

<RoleGuard roles={["admin", "catalog_manager"]}><button>+ Nouvelle montre</button></RoleGuard>

// Export CSV : bouton « Exporter » → commandes-2026-11-05.csv
<DataTable rows={orders()} exportName="commandes"
  columns={[{ key: "total", label: "Montant", help: "Total TTC de la commande.",
    csv: (o) => (o.total_cents / 100).toFixed(2).replace(".", ","), render: (o) => euros(o.total_cents) }]} />

// Liste avec loader au premier chargement puis message vide
<For each={rows() ?? []} fallback={<Empty as="li" loading={pending(rows)}>Aucune commande.</Empty>}>{…}</For>
<h3>Stock critique <Hint text="Produits sous leur seuil de réapprovisionnement." /></h3>
```

## 8. Guide de navigation et de maintenance

- Nouvel attribut ou nouvelle catégorie de montre : mettre à jour `FIELDS` de `ProductForm.tsx` **et** les
  fragments GraphQL de `pages/Catalog.tsx`, en cohérence avec `contracts/catalog/attribute_templates.json`.
- Nouvelle icône d'action : ajouter un tracé dans `ICON`.
- Rendre une colonne exportable : lui donner `csv` (valeur texte ou nombre, déjà formatée pour Excel) et passer
  `exportName` au tableau.
- Logo : le modifier dans `Brand.tsx` **et** `public/favicon.svg` (dessin dupliqué).
- Styles : sections « Tableaux (components/DataTable.tsx) », « Formulaires » et « Chargements » de `styles.css` ;
  infobulles, `.hint-i`, squelettes de listes et bouton d'export dans `layout.css`.
- Piège : `DataTable` ne pagine pas côté serveur ; il n'affiche et n'exporte que ce que la page a chargé
  (ex. 100 commandes).
- Piège : utiliser `resource.loading` au lieu de `pending(resource)` pour un loader le ferait clignoter à chaque
  rafraîchissement automatique.

---
Liens : [README parent](../README.md) · [lib/](../lib/README.md) · [public/](../../public/README.md)
