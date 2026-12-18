# ui/console/src/pages : les écrans de la console

## 1. Présentation et rôle

Un fichier par onglet de la console, plus l'écran de connexion. Chaque page est chargée à la demande
(`lazy()` dans `App.tsx`, sauf `Login`), lit ses données par `api/client.ts`, les affiche avec les composants
partagés et se rafraîchit par minuterie. Les rôles requis sont fixés dans `SECTIONS` de `App.tsx`.

Conventions communes à toutes les pages (refonte de l'interface) : titre de page et cartes accompagnés d'une aide
« i » (`Hint` de `components/Loader.tsx`), loaders au **premier** chargement seulement (`pending()`,
`SkeletonCards`, `SkeletonList`, `Empty`), tableaux exportables en CSV (`exportName` de `DataTable`), couleurs
issues des variables du thème émeraude clair / sombre.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  APP["App.tsx (routes)"] --> OV["Overview /"] & OR["Orders /commandes"] & CA["Catalog /catalogue"] & LO["Logistics /logistique"]
  APP --> FL["Flow /flux"] & OB["Observability /observabilite"] & TO["Tools /outils"] & AD["Admin /admin"] & LG["Login"]
  OV & LO & FL & OB -->|"REST"| DASH["dashboard"]
  OV & OR -->|"REST"| ORD["orders"]
  OV -->|"REST"| INV["inventory"]
  OV & CA -->|"GraphQL"| CAT["catalog"]
  OB -->|"REST"| LOGS["logs"]
  AD & LG -->|"REST"| AUTH["auth"]
  TO -->|"GET /tools.json"| NG["Nginx du front"]
  OV & OR & CA & LO & FL & OB & TO & AD & LG -.-> LD["components/Loader (Hint, squelettes)"]
  LG -.-> BR["components/Brand (Logo, ThemeButton)"]
```

## 3. Structure détaillée

```
pages/
├── Admin.tsx  Catalog.tsx  Flow.tsx  Login.tsx  Logistics.tsx
└── Observability.tsx  Orders.tsx  Overview.tsx  Tools.tsx
```

| Fichier | Route | Rôles | Rôle de l'écran |
|---|---|---|---|
| `Overview.tsx` | `/` | admin, catalog_manager, analyst, logistics | Sections titrées : **Ventes du jour** (4 KPI vs hier), **Activité et priorités** (commandes par heure aujourd'hui / hier, « À traiter »), **Alertes temps réel** (journal), **Opérations** (dernières commandes, stock critique, entrepôts), **Plateforme** (santé, admin) |
| `Orders.tsx` | `/commandes` | admin, analyst, logistics | Liste filtrable, export CSV ; transitions de statut pour admin et logistics |
| `Catalog.tsx` | `/catalogue` | admin, catalog_manager, analyst, logistics | Fiches produit (GraphQL), recherche, catégories ; création / modification (admin, catalog_manager) |
| `Logistics.tsx` | `/logistique` | admin, analyst, logistics | Remplissage des entrepôts (Spark Streaming) |
| `Flow.tsx` | `/flux` | admin | Chaîne API → Debezium → Kafka → Spark Streaming → lake, retard des consommateurs, jobs du lake, santé |
| `Observability.tsx` | `/observabilite` | admin | Santé (Prometheus), recherche de logs (Loki), journal d'audit et vérification de la chaîne |
| `Tools.tsx` | `/outils` | admin | Consoles techniques, état et liens (ports via `/tools.json`) |
| `Admin.tsx` | `/admin` | admin | Comptes, rôles, matrice des permissions, comptes techniques, accès refusés (trois tableaux exportables) |
| `Login.tsx` | (sans session) | — | Carte de connexion centrée (logo, bascule clair / sombre, « Mot de passe oublié ? ») |

## 4. Fonctionnement technique et fonctionnel

Appels par page :

| Page | Appels | Rafraîchissement |
|---|---|---|
| Overview | `GET /v1/dashboard/summary`, `GET /v1/dashboard/orders-hourly?day_offset=0` et `=1`, `GET /v1/inventory/low-stock`, GraphQL `products(first: 100)` ; `GET /v1/orders?limit=7` et `GET /v1/logistics/warehouses/fill-rate` (admin, analyst, logistics) ; `GET /v1/platform/health` (admin) ; alertes via `lib/alerts.ts` | 15 s |
| Orders | `GET /v1/orders?limit=100&from=…[&status]` (`from` = minuit il y a 0, 7 ou 30 jours), `PATCH /v1/orders/{order_id}/status` | après action |
| Catalog | GraphQL `products(filter: {search, category, status: ACTIVE}, first: 50)` ; `ProductForm` : `product`, `createProduct`, `updateProduct` | après enregistrement |
| Logistics | `GET /v1/logistics/warehouses/fill-rate` | 10 s |
| Flow | `GET /v1/platform/pipeline` | 5 s |
| Observability | `GET /v1/platform/health`, `GET /v1/logs/services`, `GET /v1/logs/search`, `GET /v1/audit?limit=50`, `GET /v1/audit/verify` | santé 5 s |
| Tools | `GET /tools.json`, sondes `fetch` no-cors vers chaque console (4 s max) | 15 s |
| Admin | `GET /v1/admin/users`, `/v1/admin/roles`, `/v1/admin/clients`, `GET /v1/admin/denials?limit=100`, `POST /v1/admin/users`, `POST /v1/admin/roles`, `PATCH`/`DELETE /v1/admin/users/{user_id}`, `POST /v1/admin/users/{user_id}/password` | après action |
| Login | `POST /v1/auth/login` (via `lib/auth.ts`) | — |

Règles métier visibles à l'écran :

- **Commandes** : transitions proposées `paid → preparing | cancelled`, `preparing → shipped | cancelled`,
  `shipped → delivered` ; motif obligatoire (fenêtre `prompt`) pour annuler. `pending`, `paid`,
  `payment_failed` sont gérés par la Saga. Période : aujourd'hui, 7 jours, « 30 derniers jours » (sans `from`).
- **Catalogue** : union GraphQL (`AutomaticAttributes`, `QuartzAttributes`, `SmartAttributes`,
  `StrapAttributes`), promotion = `currentPrice < price`, repère « BAS » à ≤ 5 pièces (affichage seulement).
- **Vue d'ensemble** : écart en % avec hier à la même heure (`previous`), hausse des refus affichée en rouge
  (`invert`), taux de refus = refus / (commandes + refus).
- **Flux** : retard des consommateurs vert ≤ 100, orange ≤ 1000, rouge au-delà ; `unavailable` signale les
  sources injoignables.
- **Observabilité** : l'écran n'envoie que des filtres (`service`, `level`, `text`, `trace_id`) ; la requête
  LogQL est construite par le service Logs et affichée. « suivre la requête » filtre sur le `trace_id`.
- **Admin** : un admin ne peut ni retirer son propre rôle admin, ni se désactiver, ni se supprimer ; mot de passe
  de 12 caractères minimum (générateur intégré). `MATRIX` est une copie de `docs/security/rbac_matrix.md`.
- **Login** : seul l'e-mail est mémorisé (`localStorage`, `watchstore.email`). Les comptes de démonstration ne
  sont plus proposés à l'écran : on saisit l'e-mail et `DEMO_PASSWORD`. « Mot de passe oublié ? » n'appelle aucune
  API : il explique que l'administrateur réinitialise le mot de passe (Comptes & accès, bouton clé). Pendant l'envoi,
  le bouton affiche un `Spinner` et « Connexion… ».
- **Exports CSV** : `commandes` (Orders), `comptes`, `comptes-techniques`, `acces-refuses` (Admin),
  `sante-services`, `audit` (Observability) ; seules les lignes filtrées sont exportées.

## 5. Flux de données et interactions

Route → page (`lazy`) → `createResource` → client API → Traefik → service → rendu ; minuteries
`setInterval(refetch, …)` nettoyées par `onCleanup` quand on quitte la page. Les écritures affichent un message
(succès ou `apiError()`) 5 s puis rechargent la liste.

## 6. Démarrage et exécution

Comptes de démonstration (créés par `seed-auth`, mot de passe `DEMO_PASSWORD` du `.env`, à saisir à la main :
l'écran de connexion ne les liste plus) : `admin@watchstore.local`, `analyst@watchstore.local`,
`logistics@watchstore.local`, `catalog_manager@watchstore.local`. Données temps réel : `make up-stream` ; pages Flux / Observabilité
complètes : `make up-all`. Console : http://localhost:8080.

## 7. Exemples pratiques

- **Faire avancer une commande** : se connecter en `logistics@…`, Commandes, filtre « Payée », icône
  « Passer en préparation » → `PATCH /v1/orders/{id}/status {"to_status":"preparing"}` → message
  « WS-2026-… : en préparation ».
- **Suivre une requête de bout en bout** : Observabilité, filtre niveau `error`, bouton « suivre la requête » sur
  une ligne → recherche par `trace_id` sur tous les services.
- **Vérifier l'audit** : Observabilité → « Vérifier l'intégrité » → « Chaîne intacte (N entrées vérifiées) ».
- **Voir une alerte en direct** : `make demo-rupture` puis Vue d'ensemble → toast + son + journal + compteur de
  la cloche.
- **Exporter les commandes payées du jour** : Commandes, filtre « Payée », période « Aujourd'hui », bouton
  « Exporter » → `commandes-AAAA-MM-JJ.csv` (colonnes Client, Statut, Date, Montant), à ouvrir dans Excel.

## 8. Guide de navigation et de maintenance

| Pour modifier… | Fichier |
|---|---|
| KPI, graphique horaire, carte « À traiter » | `Overview.tsx` (compteurs : `lib/todo.ts`) |
| Transitions de statut proposées | `NEXT` dans `Orders.tsx` (doit rester un sous-ensemble des transitions acceptées par le service orders) |
| Champs affichés par type de montre | requête `LIST` de `Catalog.tsx` |
| Légendes des requêtes de streaming | champ `topic` renvoyé par `/v1/platform/pipeline` (rien à maintenir dans `Flow.tsx`) |
| Textes d'aide « i » d'un écran | les `<Hint text=…>` et `help:` de colonnes de la page concernée |
| Colonnes exportées en CSV | `csv:` des colonnes + `exportName` du `DataTable` de la page |
| Carte de connexion | `Login.tsx` (structure) et section « Connexion » de `layout.css` |
| Liste des consoles | `TOOLS` de `Tools.tsx` + `nginx.conf` + `compose.yaml` |
| Matrice des permissions affichée | `MATRIX` de `Admin.tsx` |

Textes écrits à la main à surveiller quand la chaîne évolue : la description Spark Streaming de `Tools.tsx` (« Les 7 jobs
temps réel »), `API_SERVICES` de `Flow.tsx` (8 services, dont `shop`) et l'aide du journal des alertes
(`Overview.tsx`, qui liste les types d'alertes dont la fraude).

Erreurs fréquentes : page vide pour un rôle non prévu (403 de l'API, liste vide) ; « Prometheus ne répond pas »
→ profil `obs` arrêté ; « Journal d'audit vide » → profil `stream` arrêté. Logs utiles :
`make logs s=dashboard`, `make logs s=logs`, `make logs s=auth`.

---
Liens : [README parent](../README.md) · [components/](../components/README.md) · [lib/](../lib/README.md)
