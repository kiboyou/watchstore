# observability/grafana/provisioning/dashboards

## 1. Présentation et rôle

Déclare à Grafana le **fournisseur de tableaux** : où trouver les JSON et dans quel dossier les ranger. Monté avec
tout `observability/grafana/provisioning` sur `/etc/grafana/provisioning` (lecture seule), profil `obs`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  G["Grafana (démarrage)"] -->|lit| Y["dashboards.yml"]
  Y -->|"path /var/lib/grafana/dashboards"| J["observability/grafana/dashboards/*.json"]
  J --> F["dossier Grafana « WatchStore »"]
```

## 3. Structure détaillée

```
observability/grafana/provisioning/dashboards/
└── dashboards.yml
```

| Fichier | Rôle |
|---|---|
| `dashboards.yml` | `apiVersion: 1`, un fournisseur `watchstore` de type `file`, dossier `WatchStore`, `allowUiUpdates: true`, `options.path: /var/lib/grafana/dashboards` |

## 4. Fonctionnement technique et fonctionnel

Grafana parcourt le chemin indiqué et importe chaque `*.json` (l'`uid` du JSON sert d'identité). Il relit le
dossier périodiquement : un JSON modifié sur disque est rechargé. `allowUiUpdates` autorise l'édition dans
l'interface, sans écriture dans le fichier (monté en lecture seule).

## 5. Flux de données et interactions

Entrée : fichiers JSON de `observability/grafana/dashboards/`. Sortie : tableaux dans la base interne de Grafana (volume
`grafanadata`).

## 6. Démarrage et exécution

`make up-obs` ; prise en compte d'une modification de ce fichier : `docker compose restart grafana`.

## 7. Exemples pratiques

```bash
docker compose logs grafana | grep -i provisioning
```

## 8. Guide de navigation et de maintenance

- Un deuxième dossier de tableaux = un deuxième fournisseur dans `providers`, avec son propre `path` (à monter dans
  `observability/compose.yaml`).
- Les tableaux eux-mêmes se modifient dans `observability/grafana/dashboards/`.

---
Parent : [observability/grafana](../../README.md)
