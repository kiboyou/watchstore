# ui/console/public : fichiers statiques de la console

## 1. Présentation et rôle

`public/` contient les fichiers que Vite **copie tels quels** à la racine de `dist/`, sans les passer par le
bundler (pas de hachage dans le nom, pas d'import depuis le code). Ils sont ensuite servis par le Nginx du front,
derrière la gateway, à une URL fixe (`/<nom du fichier>`).

Aujourd'hui un seul fichier : `favicon.svg`, l'icône de l'onglet du navigateur (logo WatchStore : montre stylisée
sur un carré dégradé émeraude).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  P["public/favicon.svg"] -->|"copie (npm run build)"| D["dist/favicon.svg"]
  D -->|"image Docker : /usr/share/nginx/html"| N["Nginx du front"]
  H["index.html<br/>&lt;link rel=icon href=/favicon.svg&gt;"] -.->|"référence"| N
  B["Navigateur"] -->|"GET /favicon.svg via Traefik :8080"| N
  L["src/components/Brand.tsx (Logo)"] -.->|"même dessin, dupliqué"| P
```

| Sens | Qui / quoi | Protocole |
|---|---|---|
| Entrant | `index.html` (balise `<link rel="icon">`), navigateur | HTTP `GET /favicon.svg` |
| Sortant | aucun (fichier statique) | — |
| Lien de cohérence | composant `Logo` de `src/components/Brand.tsx` (même tracé, en JSX) | copie manuelle |

## 3. Structure détaillée

```
public/
├── README.md
└── favicon.svg
```

| Fichier | Rôle |
|---|---|
| `favicon.svg` | Icône de l'onglet, SVG 64 × 64 : carré arrondi dégradé `#10b981` → `#047857`, boîtier, bracelet, couronne et aiguilles en blanc. Référencée par `index.html`. Un commentaire XML en tête rappelle qu'elle doit rester identique au `Logo`. |

## 4. Fonctionnement technique et fonctionnel

- Vite copie le contenu de `public/` à la racine de `dist/` au `npm run build` ; en développement (`npm run dev`),
  il le sert directement sur `http://localhost:5173/favicon.svg`.
- Aucune configuration particulière : `vite.config.ts` garde le dossier `public/` par défaut.
- En production, `ui/console/nginx.conf` met les `.svg` en cache 7 jours
  (`location ~* \.(js|css|svg|png|woff2)$`) : une modification du favicon peut demander un rechargement forcé.
- Le dessin existe en deux exemplaires : ce fichier (onglet du navigateur) et le composant `Logo`
  (`src/components/Brand.tsx`, barre latérale et page de connexion), qui génère un identifiant de dégradé unique
  par instance. Les deux sont maintenus à la main.

## 5. Flux de données et interactions

1. `npm run build` (dans l'étape `build` de `ui/console/Dockerfile`) copie `public/favicon.svg` dans `dist/`.
2. L'étape Nginx copie `dist/` dans `/usr/share/nginx/html`.
3. Le navigateur charge `index.html`, lit `<link rel="icon" type="image/svg+xml" href="/favicon.svg">` et demande
   `/favicon.svg` ; Traefik route `PathPrefix(/)` vers le conteneur `frontend`, Nginx sert le fichier.

## 6. Démarrage et exécution

Rien à lancer séparément :

```bash
make restart s=frontend      # reconstruit l'image : le nouveau favicon est copié dans dist/
cd frontend && npm run dev   # en local : http://localhost:5173/favicon.svg
```

Aucune variable d'environnement.

## 7. Exemples pratiques

```bash
curl -sI http://localhost:8080/favicon.svg
# HTTP/1.1 200 OK
# Content-Type: image/svg+xml
# Cache-Control: public
```

Quel fichier ouvrir pour… :

| Besoin | Fichier |
|---|---|
| Changer l'icône de l'onglet | `public/favicon.svg` **et** `Logo` dans `src/components/Brand.tsx` |
| Changer la balise qui la référence | `index.html` |
| Ajouter un fichier servi à URL fixe (ex. `robots.txt`) | le déposer dans `public/` |

## 8. Guide de navigation et de maintenance

- Un fichier placé ici est public et servi tel quel : ne jamais y mettre de secret ni de configuration.
- Pour un fichier importé par le code (image utilisée dans un composant), préférer un import depuis `src/` : Vite
  le hache et gère le cache.
- `/tools.json` n'est **pas** ici : il est produit par Nginx à partir du `.env` (`ui/console/nginx.conf`).
- Favicon pas à jour après modification : cache navigateur de 7 jours, recharger sans cache.

---
Liens : [README parent](../README.md) · [src/components/](../src/components/README.md)
