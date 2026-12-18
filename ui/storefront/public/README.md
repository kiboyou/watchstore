# ui/storefront/public/ : fichiers statiques copiés tels quels

## 1. Présentation et rôle

Dossier `public/` de Vite : son contenu n'est pas compilé, il est copié à la racine de `dist/` par `vite build`, puis
servi par Nginx (image `ui/storefront`). Il ne contient aujourd'hui que l'icône d'onglet de la boutique.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  PUB["public/favicon.svg"] -->|"vite build : copie"| DIST["dist/favicon.svg"]
  DIST -->|"COPY --from=build"| NG["Nginx storefront<br/>/usr/share/nginx/html"]
  HTML["index.html<br/>link rel=icon href=/favicon.svg"] --> NG
  NG -->|"GET /favicon.svg (cache 7 jours)"| NAV["Navigateur"]
```

Entrant : `index.html` (balise `<link rel="icon">`). Sortant : aucun.

## 3. Structure détaillée

```
public/
├── README.md
└── favicon.svg
```

| Fichier | Rôle |
|---|---|
| `favicon.svg` | Icône d'onglet 64 × 64 : carré arrondi en dégradé émeraude (`#10b981` → `#047857`), cadran et aiguilles blancs. Même dessin que `ui/console/public/favicon.svg` (icône de la console). Image : aucun en-tête ajouté. |

## 4. Fonctionnement technique et fonctionnel

Fichier servi à l'adresse `/favicon.svg` (chemin absolu, indépendant de la route courante). Le composant `Logo` de
`src/icons.tsx` reprend le même dessin pour l'en-tête et le pied de page, avec des couleurs inversées.

## 5. Flux de données et interactions

Build : `public/` → `dist/` → image Nginx. Exécution : le navigateur demande `/favicon.svg` ; la règle
`location ~* \.(js|css|svg|png|webp|woff2)$` de `ui/storefront/default.conf.template` le met en cache 7 jours.

## 6. Démarrage et exécution

Rien à lancer : `docker compose up -d --build storefront` après une modification (fichier intégré à l'image).

## 7. Exemples pratiques

```bash
curl -sI localhost:8090/favicon.svg | grep -iE 'content-type|expires'   # image/svg+xml, Expires dans 7 jours
```

| Pour… | Ouvrir |
|---|---|
| Changer l'icône d'onglet | `favicon.svg` (et `Logo` dans `src/icons.tsx` pour rester cohérent) |
| Ajouter un fichier statique (robots.txt, image) | le déposer ici ; il sera servi à la racine |

## 8. Guide de navigation et de maintenance

- Un fichier placé ici est public et servi tel quel : jamais de secret ni de configuration.
- Le cache navigateur de 7 jours peut masquer une nouvelle icône : recharger sans cache.

---
Liens : [README parent (storefront)](../README.md) · [src/](../src/README.md)
