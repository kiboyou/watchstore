# docs/diagrams/ : schémas Graphviz du projet

## 1. Présentation et rôle

Ce dossier contient les **schémas d'architecture** de WatchStore, écrits en Graphviz (`.dot`, la source) et rendus en
images (`.png`, versionnées pour être lues sans outil). Ils servent au dossier de soutenance, aux ADR et à la
découverte du projet. Les schémas Mermaid des README et de `docs/FLUX.md` sont complémentaires (plus détaillés,
rendus directement par GitHub).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  DOT["*.dot (sources)"] -->|"dot -Tpng -Gdpi=200"| PNG["*.png (images)"]
  PNG --> FLUX["docs/FLUX.md<br/>(images complémentaires)"]
  PNG --> DOSSIER["dossier de soutenance"]
  CODE["code, data/, gateway/, observability/"] -.->|"décrits par"| DOT
```

- **Entrant** : cité par `docs/FLUX.md` (section 1) et `docs/README.md`.
- **Sortant** : aucune dépendance d'exécution ; seul Graphviz (`dot`) est nécessaire pour régénérer.

## 3. Structure détaillée

```
docs/diagrams/
├── README.md
├── architecture.dot   architecture.png
├── lake.dot           lake.png
├── logging.dot        logging.png
├── monorepo.dot       monorepo.png
├── pg_schema.dot      pg_schema.png
└── saga.dot           saga.png
```

Chaque `.dot` commence par un en-tête de commentaires `//` (ce que montre le schéma, commande de régénération).
Les `.png` sont **générés** depuis les `.dot`.

| Fichier | Ce qu'il montre | Code correspondant | Quand le lire |
|---|---|---|---|
| `architecture.dot` / `.png` | Vue d'ensemble en 5 couches : sources, ingestion et streaming, stockage, services derrière Traefik, consommateurs | tout le dépôt | Première découverte, soutenance |
| `monorepo.dot` / `.png` | Organisation du dépôt par langage autour de `contracts/` | `services/`, `libs/`, `data/`, `ui/` (le diagramme date d'avant ADR-022) | Comprendre les règles du monorepo (ADR-019) |
| `pg_schema.dot` / `.png` | Schéma relationnel PostgreSQL : schémas `orders`, `inventory`, `payments`, `auth` ; liens logiques entre schémas | `data/databases/postgres/sql/` | Écrire une requête SQL, comprendre ADR-003/004 |
| `saga.dot` / `.png` | Étapes de la Saga de commande et compensations | `services/orders-service/app/saga.py` | Comprendre `POST /v1/orders` (ADR-012) |
| `lake.dot` / `.png` | Zones raw, staging, quarantine, curated, consumption | `data/lakehouse/jobs/` | Avant de toucher le lake (ADR-005) |
| `logging.dot` / `.png` | Chaîne des logs : conteneurs, Fluent Bit, Loki, Kafka audit, service Logs | `observability/fluent-bit/`, `services/logs-service/` | Avant de chercher un log ou d'ajouter un champ (ADR-020) |

## 4. Fonctionnement technique et fonctionnel

- Graphviz `dot`, police « DejaVu Sans », nœuds `rounded,filled` ; `pg_schema.dot` utilise des étiquettes HTML
  (`<table>`) pour dessiner les tables.
- Couleurs par domaine (bleu nuit pour la gateway et les en-têtes, jaune pour Python, violet pour PHP, bleu clair pour
  Java, brique pour Kafka) cohérentes d'un schéma à l'autre.
- Les commentaires `//` sont ignorés par `dot` : ils n'influencent pas le rendu.

## 5. Flux de données et interactions

Pas de flux à l'exécution. Le flux de travail est : modifier le `.dot` → régénérer le `.png` → versionner les deux.

## 6. Démarrage et exécution

Prérequis : Graphviz (`sudo apt install graphviz` ou `brew install graphviz`).

```bash
dot -Tpng -Gdpi=200 docs/diagrams/architecture.dot -o docs/diagrams/architecture.png   # un schéma
for f in docs/diagrams/*.dot; do dot -Tpng -Gdpi=200 "$f" -o "${f%.dot}.png"; done      # tous
```

## 7. Exemples pratiques

```bash
dot -Tsvg docs/diagrams/saga.dot -o /tmp/saga.svg     # version vectorielle pour un document
dot -Tpng docs/diagrams/lake.dot > /dev/null && echo OK  # vérifier qu'un .dot est valide
```

| Je veux… | Fichier |
|---|---|
| Montrer le système entier en une image | `architecture.png` |
| Expliquer la compensation de la Saga | `saga.png` (version séquence : `docs/FLUX.md`, section 6) |
| Voir les tables et clés | `pg_schema.png` |

## 8. Guide de navigation et de maintenance

- **Après un changement d'architecture** : mettre à jour le `.dot` concerné, régénérer l'image, vérifier que
  `docs/FLUX.md` reste cohérent.
- **Piège** : un `.png` non régénéré après modification du `.dot` montre l'ancienne version ; toujours versionner les
  deux ensemble.

---
Liens : [README parent](../README.md)
