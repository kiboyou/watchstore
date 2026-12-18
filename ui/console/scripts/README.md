# ui/console/scripts : génération des types depuis les contrats

## 1. Présentation et rôle

Ce dossier contient l'outillage de build du front, aujourd'hui un seul script : `gen-api.mjs`. Il met en œuvre le
principe « contrats d'abord » côté navigateur : les types TypeScript des API REST ne sont jamais écrits à la main,
ils sont générés depuis `contracts/openapi/*.v1.yaml`. Si un contrat change et que le code du front ne suit pas,
`tsc --noEmit` (dans `npm run build`) échoue, en CI comme dans l'image Docker.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  C["contracts/openapi/<br/>orders, inventory, payments,<br/>auth, dashboard, logs .v1.yaml"] -->|"lecture fichiers"| G["scripts/gen-api.mjs<br/>(openapi-typescript via npx)"]
  G -->|"écrit"| T["src/api/generated/*.ts<br/>(non versionné)"]
  T -->|"import type paths"| CL["src/api/client.ts"]
  P["npm run gen:api / npm run build"] --> G
  CI["CI job front · Dockerfile frontend"] --> P
```

| Sens | Qui / quoi | Moyen |
|---|---|---|
| Entrant | `npm run gen:api`, donc `npm run build` (CI, `ui/console/Dockerfile`) | script npm |
| Sortant | `../contracts/openapi/<service>.v1.yaml` | lecture de fichiers |
| Sortant | `src/api/generated/<service>.ts` | écriture de fichiers |

## 3. Structure détaillée

```
scripts/
└── gen-api.mjs
```

| Fichier | Rôle |
|---|---|
| `gen-api.mjs` | Pour chaque service de la liste `orders, inventory, payments, auth, dashboard, logs`, lance `npx openapi-typescript ../contracts/openapi/<s>.v1.yaml -o src/api/generated/<s>.ts`. **Point d'entrée** de `npm run gen:api`. Ses sorties sont des **fichiers générés**. |

## 4. Fonctionnement technique et fonctionnel

- Exécution synchrone (`execSync`, sortie héritée) : la première erreur (contrat YAML invalide) arrête le build.
- Chemins relatifs : le script doit être lancé depuis `ui/console/` (c'est le cas via npm). Dans l'image, le
  Dockerfile copie `contracts/` en `/app/contracts` et le front en `/app/frontend`, ce qui conserve `../contracts`.
- Chaque fichier généré exporte `paths` (et `components`, `operations`) ; `client.ts` n'utilise que `paths`.
- `payments` est généré mais aucun client n'est créé dans `client.ts` (le front n'appelle pas les paiements).
- Le contrat GraphQL du catalogue n'est pas traité ici.

## 5. Flux de données et interactions

1. `npm run build` → `npm run gen:api` → `gen-api.mjs`.
2. `openapi-typescript` lit chaque YAML et écrit `src/api/generated/<s>.ts`.
3. `tsc --noEmit` compile `src/` contre ces types ; `vite build` produit `dist/`.

## 6. Démarrage et exécution

Prérequis : Node 22 et `npm install` (fournit `openapi-typescript` en devDependency).

```bash
cd frontend
npm run gen:api          # régénère uniquement les types
npm run build            # gen:api + tsc --noEmit + vite build
```

Aucune variable d'environnement. Aucun service à démarrer.

## 7. Exemples pratiques

```bash
cd frontend && npm run gen:api
ls src/api/generated
# auth.ts  dashboard.ts  inventory.ts  logs.ts  orders.ts  payments.ts

# Après modification d'un contrat (ex. renommer un champ de contracts/openapi/orders.v1.yaml)
npm run gen:api && npx tsc --noEmit
# src/pages/Orders.tsx: error TS2339: Property '…' does not exist …  → corriger l'écran
```

## 8. Guide de navigation et de maintenance

- **Nouveau contrat REST consommé par le front** : ajouter le nom du service au tableau `services`, puis créer le
  client dans `src/api/client.ts` (`make<XPaths>("/v1")`).
- **Ne jamais modifier** `src/api/generated/` : il est écrasé à chaque build et ignoré par git.
- **Erreur fréquente** : `ENOENT … contracts/openapi/…` → script lancé hors de `ui/console/`.
- Logs : sortie de `npm run build` ou du job CI `front` ; en image, `docker compose build frontend`.

---
Liens : [README parent](../README.md)
