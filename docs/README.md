# docs/ : documentation versionnée

| Dossier | Contenu |
|---|---|
| `GUIDE_UTILISATION.md` | guide d'utilisation : installation, comptes, console, boutique, démonstrations |
| `GRILLE_COMPETENCES.md` | grille du bloc 1 (C1.1 à C2.4) : chaque critère relié à sa preuve et à sa commande |
| `VEILLE_TECHNOLOGIQUE.md` | veille streaming et traitement : critères, solutions comparées, pistes surveillées |
| `adr/` | 22 Architecture Decision Records |
| `diagrams/` | sources Graphviz (.dot) et images : architecture, monorepo, PostgreSQL, Saga, lake |
| `security/rbac_matrix.md` | matrice des droits et scopes des comptes techniques |
| `data/lakehouse/zones.md` | zones du lakehouse et règles de passage |
| `streaming/jobs.md` | jobs Spark Structured Streaming, fenêtres, garanties |
| `logging.md` | chaîne des logs : format, collecte, stockage, recherche, audit |

Régénérer une image : `dot -Tpng -Gdpi=200 docs/diagrams/architecture.dot -o docs/diagrams/architecture.png`.

## 1. Présentation et rôle

`docs/` rassemble la documentation **transverse** du projet : celle qui ne décrit pas un seul dossier de code. On y
trouve le parcours complet des données (`FLUX.md`), les décisions d'architecture (ADR), les schémas, la matrice des
droits, l'organisation du lake, les jobs temps réel, la chaîne des logs et le planning de l'équipe.

La documentation propre à un dossier (un service, un composant d'infrastructure) est dans le `README.md` de ce
dossier ; `docs/` renvoie vers le code et le code fait foi en cas d'écart.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  D["docs/"] -->|"décrit"| CODE["services/, data/, gateway/,<br/>observability/, ui/"]
  D -->|"s'appuie sur"| C["contracts/"]
  R["README.md racine"] -->|"renvoie vers"| D
  LB["conteneur lake-batch"] -->|"écrit docs/lake/out/catalog.html<br/>(volume monté, non versionné)"| D
  DOT["Graphviz dot"] -->|"*.dot → *.png"| D
```

- **Entrant** : lu par l'équipe et les relecteurs ; le conteneur `lake-batch` monte `./docs/lake/out` sur
  `/opt/lake/out` (`data/lakehouse/compose.yaml`) pour y écrire la page HTML du catalogue de données.
- **Sortant** : aucune dépendance d'exécution. Les images `.png` sont produites par Graphviz.

## 3. Structure détaillée

```
docs/
├── README.md
├── FLUX.md                parcours complet des données, de bout en bout (16 sections)
├── logging.md             chaîne des logs (ADR-020)
├── adr/                   adr-001.md … adr-020.md + index
├── diagrams/              *.dot (sources) et *.png (images générées)
├── data/lakehouse/                  zones.md (+ out/ créé à l'exécution, non versionné)
├── planning/              PLANNING.md + WatchStore_Planning_2_personnes.xlsx
├── security/              rbac_matrix.md
└── streaming/             jobs.md
```

| Fichier / dossier | Rôle | Quand le lire |
|---|---|---|
| `FLUX.md` | Chemin d'une requête, authentification, Saga, outbox/Debezium, topics Kafka, Spark Structured Streaming, Dashboard, front, lake, logs, observabilité, dépannage | Pour comprendre le système de bout en bout ou diagnostiquer une panne (section 15) |
| `logging.md` | Format, collecte, stockage, recherche et audit des logs | Avant d'ajouter des logs ou de chercher un incident |
| [`adr/`](adr/README.md) | Décisions d'architecture (contexte, options, décision, conséquences) | Pour savoir **pourquoi** un choix a été fait |
| [`diagrams/`](diagrams/README.md) | Schémas Graphviz : architecture, monorepo, PostgreSQL, Saga, lake, logs | Pour une vue d'ensemble visuelle (soutenance, dossier) |
| [`data/lakehouse/`](../data/lakehouse/README.md) | Zones du lakehouse et planning des jobs batch | Avant de toucher `data/lakehouse/` |
| [`planning/`](planning/README.md) | Planning sur 4 semaines à 2 personnes | Pour savoir qui fait quoi et quand |
| [`security/`](security/README.md) | Matrice des droits (rôles × routes) et scopes | Avant d'ajouter une route ou un rôle |
| [`streaming/`](streaming/README.md) | Jobs Spark Structured Streaming, fenêtres, seuils, garanties | Avant de toucher `data/spark-streaming/` |

`*.png` de `diagrams/` sont **générés** depuis les `.dot` (mais versionnés).

## 4. Fonctionnement technique et fonctionnel

- Documentation en Markdown, en français ; les schémas de séquence et de flux en Mermaid (rendus par GitHub) ou en
  Graphviz (`diagrams/`).
- **Règle de vérité** : chaque affirmation cite le fichier qui la porte ; `FLUX.md` signale ce qui n'est pas
  implémenté (repère « Non implémenté »).
- **ADR** : une fiche par décision, numérotée, statut « Proposée » puis « Acceptée » après relecture en pull request.

## 5. Flux de données et interactions

Ordre de lecture conseillé pour découvrir le projet :

```mermaid
flowchart LR
  A["README.md racine"] --> B["docs/FLUX.md<br/>sections 1 à 4"]
  B --> C["diagrams/architecture.png"]
  C --> D["FLUX.md sections 5 à 14"]
  D --> E["adr/ (pourquoi)"]
  D --> F["security/, streaming/, data/lakehouse/, logging.md<br/>(détail par domaine)"]
```

## 6. Démarrage et exécution

Rien à exécuter pour lire. Pour régénérer les images (Graphviz installé, ex. `apt install graphviz`) :

```bash
for f in docs/diagrams/*.dot; do dot -Tpng -Gdpi=200 "$f" -o "${f%.dot}.png"; done
```

La page `docs/lake/out/catalog.html` n'existe qu'après le job `catalog_refresh` (profil `lake`, voir `data/lakehouse/README.md`).

## 7. Exemples pratiques

| Question | Où lire |
|---|---|
| Pourquoi Spark Structured Streaming pour le temps réel ? | `adr/adr-021.md` (lake : `adr/adr-008.md`) |
| Quel rôle peut appeler `PATCH /v1/orders/{id}/status` ? | `security/rbac_matrix.md` |
| À quel rythme les KPI sont-ils mis à jour ? | `FLUX.md`, section 9 ; `streaming/README.md` |
| À quelle heure tourne le job `curated` ? | `data/lakehouse/zones.md` (et `data/cron/ofelia.ini`) |
| Comment suivre une requête dans les logs ? | `logging.md` |
| Les KPI restent à zéro | `FLUX.md`, section 15 « Dépannage » |

```bash
grep -rn "outbox" docs/*.md docs/*/*.md | head     # retrouver où un mécanisme est documenté
```

## 8. Guide de navigation et de maintenance

- **Nouvelle décision** : copier une fiche de `adr/`, numéro suivant, statut « Proposée », ajouter la ligne dans
  `adr/README.md`.
- **Comportement du code modifié** : mettre à jour la section concernée de `FLUX.md` et le document de domaine
  (`streaming/jobs.md`, `data/lakehouse/zones.md`, `security/rbac_matrix.md`, `logging.md`).
- **Schéma modifié** : éditer le `.dot`, régénérer le `.png` et versionner les deux.
- **Piège** : `docs/lake/out/` est créé par le conteneur `lake-batch` ; il n'est pas versionné.

---
Liens : [README parent](../README.md) · [adr/](adr/README.md) · [diagrams/](diagrams/README.md) ·
[data/lakehouse/](../data/lakehouse/README.md) · [planning/](planning/README.md) · [security/](security/README.md) ·
[streaming/](streaming/README.md)
