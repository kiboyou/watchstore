# ui/console/src/lib : session, temps réel et utilitaires

## 1. Présentation et rôle

Services transverses du front, sans interface : la session JWT (`auth.ts`), la lecture du flux SSE des alertes
(`sse.ts`), le flux d'alertes partagé avec son et notification (`alerts.ts`), les compteurs « À traiter »
(`todo.ts`), le formatage français (`format.ts`), le thème clair / sombre et l'état d'interface mémorisé
(`theme.ts`), et les infobulles automatiques (`autotitle.ts`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  LG["pages/Login"] --> AU["auth.ts"]
  API["api/client.ts"] --> AU
  SSE["sse.ts"] --> AU
  AL["alerts.ts"] --> SSE
  AL --> API
  TD["todo.ts"] --> API
  TD --> AU
  APP["App.tsx"] --> AL & TD & AU
  OV["pages/Overview"] --> AL & TD
  APP --> TH["theme.ts (stored)"]
  BR["components/Brand (ThemeButton)"] --> TH
  IDX["index.tsx"] --> AT["autotitle.ts"]
  TH -.->|"data-theme"| HTML["&lt;html&gt; + variables CSS"]
  AT -.->|"attribut title"| DOM["DOM de la page"]
  AU -->|"POST /v1/auth/login, /v1/auth/refresh"| AUTH["service auth"]
  SSE -->|"SSE GET /v1/dashboard/alerts/stream"| D["service dashboard"]
```

## 3. Structure détaillée

```
lib/
├── alerts.ts
├── auth.ts
├── autotitle.ts
├── format.ts
├── format.test.ts
├── sse.ts
├── theme.ts
└── todo.ts
```

| Fichier | Rôle |
|---|---|
| `auth.ts` | Signal `session` restauré depuis `sessionStorage` (persiste après rechargement dans l'onglet courant), `login()`, `logout()`, `accessToken()` (refresh 1 min avant expiration), `hasRole()`, type `Role`. |
| `sse.ts` | `subscribeAlerts(onAlert)` : SSE par `fetch` en flux avec `Authorization`, reconnexion 2 s ; type `LiveAlert`. |
| `alerts.ts` | `liveAlerts()` (singleton : historique + direct, 50 dernières, `latest` en toast 8 s, son), `playAlert()`, `resetAlerts()`. |
| `todo.ts` | `todo()` (singleton : compteurs rafraîchis toutes les 20 s), `resetTodo()`. |
| `format.test.ts` | Tests Vitest de `format.ts` (`npm test`) : euros, int, `count` (« 100+ »), `ago`, un libellé `ALERT_TYPE` par type d'alerte Spark. |
| `format.ts` | `euros`, `dateTime`, `pct`, `int`, `count` (compteur plafonné, « 100+ »), `ago` ; libellés `ORDER_STATUS`, `ALERT_TYPE` (dont les 4 types de fraude), `SEVERITY`. |
| `theme.ts` | Signal `theme()` (`light` / `dark`, initialisé depuis `<html data-theme>` ou la préférence système), `toggleTheme()` ; `stored(key, défaut)` : signal persistant en JSON dans `localStorage`. |
| `autotitle.ts` | `startAutoTitles()` : pose un `title` sur tout élément interactif ou en-tête qui n'a ni `title` ni `data-tip`, au démarrage puis à chaque ajout dans le DOM. |

## 4. Fonctionnement technique et fonctionnel

- **JWT** : `login()` reçoit `access_token` (RS256, 15 min), `refresh_token`, `expires_in`, lit `sub` et `roles`
  dans le payload (sans vérifier la signature : c'est le rôle de Traefik et des services). Les jetons sont dans
  `sessionStorage` : la session reste ouverte après rechargement dans le même onglet et s'efface à sa fermeture.
  `accessToken()` renouvelle via `POST /v1/auth/refresh` (refresh à usage unique) ; un échec déconnecte.
- **SSE** : `EventSource` ne permet pas d'en-tête `Authorization`, d'où `fetch` + `TextDecoderStream`. Les
  événements sont séparés par une ligne vide ; seule la ligne `data: ` est décodée en JSON. Le serveur envoie un
  `: keep-alive` chaque seconde.
- **Alertes** : son Web Audio. Critique : 2 bips à 988 Hz puis 1319 Hz ; attention : 1 bip à 660 Hz ; info :
  silencieux ; au plus un son toutes les 3 s (sauf test). Préférence dans `localStorage` (`watchstore.sound`).
  Activer le son joue un bip de confirmation (et débloque l'audio du navigateur par ce clic).
- **Compteurs** : `critical`/`warning` = alertes de la dernière heure ; `lowStock`, `outOfStock` (disponible = 0) ;
  `saturated` (statut `saturation_proche`) ; `degraded` (santé ≠ `ok`) ; `failedPayments`, `pendingOrders`
  (commandes du jour, `limit=ORDERS_CAP` = 100, maximum du contrat) avec `failedPaymentsMore` / `pendingOrdersMore`
  vrais quand l'API renvoie un `next_cursor` (plus de 100 commandes) : affichage « 100+ » via `count()`. Chaque requête n'est faite que pour les rôles autorisés (les rôles sont lus à la
  création du singleton).
- Les singletons utilisent `createRoot` pour vivre hors des composants ; `reset*()` les détruit à la déconnexion.
- **Types d'alertes** (`ALERT_TYPE`) : `low_stock`, `payment_failure_spike`, `order_peak` (`OrderPeakJob`),
  `abandoned_cart`, `warehouse_saturation` et, depuis le job Spark `fraud_detection`, `fraud_repeated_refusals`,
  `fraud_multiple_cards`, `fraud_order_burst` (critiques) et `fraud_abnormal_amount` (attention). Un type absent
  s'affiche avec son code brut ; `format.test.ts` vérifie que les neuf types du `CHECK` de `analytics.alerts` ont un libellé.
- **Thème** : `index.html` pose `data-theme` avant le premier rendu à partir de `watchstore.theme` ; `theme.ts`
  relit cet attribut (sinon `matchMedia("(prefers-color-scheme: dark)")`). `toggleTheme()` écrit l'attribut et la clé.
  Les couleurs sont uniquement des variables CSS (`styles.css`).
- **État d'interface** : `stored()` renvoie `[lecture, écriture]` ; l'écriture met à jour le signal et
  `localStorage` (erreurs de stockage ignorées : navigation privée, quota). Clés utilisées par `App.tsx` :
  `watchstore.sidebar.rail`, `watchstore.sidebar.closed`, `watchstore.alerts.seen`.
- **Infobulles automatiques** : le texte vient, dans l'ordre, de `aria-label`, du `placeholder` ou du `<label>`
  d'un champ, du libellé d'une liste (`Choisir : …`), sinon du texte de l'élément (120 caractères max). Un
  `MutationObserver` regroupe les passes par `requestAnimationFrame`. Les explications métier restent écrites à la
  main (`data-tip`, `Hint`).

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant AL as alerts.ts
  participant S as sse.ts
  participant D as dashboard
  AL->>D: GET /v1/dashboard/alerts (historique)
  AL->>S: subscribeAlerts(cb)
  S->>D: GET /v1/dashboard/alerts/stream (Bearer)
  loop flux
    D-->>S: event: alert / data: {...}
    S-->>AL: onAlert(alerte)
    AL-->>AL: liste (50), son, latest (toast 8 s)
  end
  Note over S,D: coupure → nouvelle tentative après 2 s
```

## 6. Démarrage et exécution

Modules importés par l'application, pas d'exécution autonome. Aucune variable d'environnement. Pour avoir des
alertes : `make up-stream` (jobs Spark Structured Streaming) puis par exemple `make demo-rupture`.

## 7. Exemples pratiques

```ts
import { login, hasRole, accessToken } from "./auth";
const err = await login("logistics@watchstore.local", "<DEMO_PASSWORD>");  // null si OK
hasRole("admin", "logistics");                                             // true
const jwt = await accessToken();                                           // renouvelé si besoin

import { ago, euros } from "./format";
euros(129900);   // "1 299,00 €"
ago(new Date(Date.now() - 180_000).toISOString());   // "il y a 3 min"
ALERT_TYPE["fraud_multiple_cards"];                   // "Fraude : cartes multiples"

import { theme, toggleTheme, stored } from "./theme";
toggleTheme();                                        // <html data-theme="dark">, localStorage watchstore.theme = "dark"
const [rail, setRail] = stored("watchstore.sidebar.rail", false);
setRail(true);                                        // localStorage : watchstore.sidebar.rail = "true"
```

## 8. Guide de navigation et de maintenance

- Nouveau type d'alerte émis par Spark : ajouter son libellé dans `ALERT_TYPE` (`format.ts`) et le type dans `format.test.ts`.
- Nouvel état d'interface à retenir entre deux visites : `stored("watchstore.<nom>", défaut)` ; ne jamais y
  ranger le jeton ni une donnée sensible.
- Un élément affiche une infobulle inattendue : lui donner un `title` ou un `data-tip` explicite (prioritaires sur
  `autotitle.ts`), ou un `aria-label` plus juste.
- Nouveau statut de commande : `ORDER_STATUS` (`format.ts`) et, si besoin, `TONE`/`NEXT` de `pages/Orders.tsx`.
- Nouvelle pastille de menu : calculer le compteur dans `todo.ts`, le brancher dans `SECTIONS` (`App.tsx`).
- Pas d'alertes : vérifier `make logs s=dashboard` et que le profil `stream` tourne ; dans le navigateur, onglet
  Réseau, la requête `alerts/stream` doit rester ouverte.
- Piège : appeler `liveAlerts()` ou `todo()` avant la connexion crée le singleton avec une session vide.
- Piège : `theme.ts` lit `document` et `matchMedia` dès son import : il ne peut pas être importé hors navigateur
  (tests Node sans DOM).

---
Liens : [README parent](../README.md) · [components/](../components/README.md)
