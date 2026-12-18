# .github/ : collaboration et intégration continue sur GitHub

## 1. Présentation et rôle

Ce dossier contient tout ce que GitHub lit pour organiser le travail de l'équipe (2 personnes, 4 semaines) :

- **qui relit quoi** : `CODEOWNERS` désigne les relecteurs obligatoires par dossier ;
- **comment proposer une modification** : `pull_request_template.md` (définition de fini) ;
- **comment suivre une tâche** : `ISSUE_TEMPLATE/tache.md` (une issue par tâche du planning) ;
- **ce qui est vérifié automatiquement** : `workflows/ci.yml` (lint, secrets, contrats, tests, bout en bout).

Les règles humaines (branches, commits, revues, définition de fini) sont dans [CONTRIBUTING.md](../CONTRIBUTING.md).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  DEV["Développeur"] -->|"git push / PR vers develop"| GH["GitHub"]
  GH --> CO["CODEOWNERS<br/>relecteurs requis"]
  GH --> PRT["pull_request_template.md"]
  GH --> IT["ISSUE_TEMPLATE/tache.md"]
  GH --> CI["workflows/ci.yml"]
  CI -->|"lit et teste"| REPO["contracts, services, libs, streaming,<br/>lake, frontend, observability/fluent-bit, tests/e2e"]
  CI -->|"make up + make test-e2e"| STACK["Pile Docker Compose<br/>sur le runner"]
```

| Sens | Avec | Détail |
|---|---|---|
| Entrant | GitHub (push, pull request) | déclenche `ci.yml`, applique `CODEOWNERS` et les modèles |
| Sortant | tout le dépôt | la CI lit le code, `ci/validate_contracts.py`, `scripts/init-env.sh`, `Makefile` |

## 3. Structure détaillée

```
.github/
├── README.md
├── CODEOWNERS
├── pull_request_template.md
├── ISSUE_TEMPLATE/
│   ├── README.md
│   └── tache.md
└── workflows/
    ├── README.md
    └── ci.yml
```

| Fichier / dossier | Rôle |
|---|---|
| `CODEOWNERS` | Propriétaires par chemin. Règle générale `*` puis règles par dossier : `@personne-1` (volets 1 et 3 : services, libs, front, PostgreSQL, MongoDB, Traefik, tests) et `@personne-2` (volets 2 et 4 : streaming, lake, service logs, tools, `.github/`, Kafka, MinIO, observabilité, cron) ; `contracts/` et `docs/` aux deux. La dernière règle correspondante l'emporte. |
| `pull_request_template.md` | Corps pré-rempli de chaque PR : tâche `T__`, ce qui change, comment vérifier, cases de la définition de fini (contrat respecté, tests nominal + erreur, démarrage `docker compose` avec `/healthz`, documentation et ADR, démonstration à un autre membre). |
| `ISSUE_TEMPLATE/` | Modèle d'issue « Tâche du planning » ([README](ISSUE_TEMPLATE/README.md)). |
| `workflows/` | Workflow CI unique `ci.yml` ([README](workflows/README.md)). |

## 4. Fonctionnement technique et fonctionnel

- **Revue obligatoire** : GitHub ajoute automatiquement les propriétaires du chemin modifié comme relecteurs. Les
  identifiants `@personne-1` et `@personne-2` sont des espaces réservés à remplacer par les vrais comptes GitHub
  (commentaire en tête de `CODEOWNERS`) ; GitHub ignore un propriétaire qui n'existe pas.
- **CI sélective** : seuls les langages dont le dossier (ou un contrat) a changé sont testés ; le parcours de bout en
  bout ne tourne qu'après un push sur `main` ou `develop`.
- **Équivalent local** : `.pre-commit-config.yaml` à la racine (`make hooks`) reprend les vérifications rapides.

## 5. Flux de données et interactions

Tâche du planning → issue (`tache.md`) → branche `feat/Tnn-...` → pull request vers `develop`
(`pull_request_template.md`, relecteurs `CODEOWNERS`) → CI (`ci.yml`) verte → fusion → au jalon, `develop` fusionné
dans `main` (push : CI + `e2e`).

## 6. Démarrage et exécution

Rien à démarrer localement. Pour exécuter les mêmes vérifications avant de pousser :

```bash
make hooks              # installe pre-commit (gitleaks, ruff, contrats, compose, YAML/JSON)
pre-commit run --all-files
make test               # tests unitaires Python + contrats
make up && make test-e2e
```

| Variable | Rôle | Défaut |
|---|---|---|
| `GITHUB_TOKEN` | Utilisé par gitleaks dans la CI | fourni par GitHub |
| `HOST_UID` | uid du conteneur `auth` dans le job `e2e` | `1000` (`$(id -u)` en CI) |

## 7. Exemples pratiques

| Je veux… | Fichier à ouvrir |
|---|---|
| Savoir pourquoi un job CI a été sauté | `workflows/ci.yml`, job `changes` (filtres) |
| Ajouter un relecteur pour un nouveau service | `CODEOWNERS` (une ligne `/services/<nom>/  @compte`) |
| Changer la définition de fini d'une PR | `pull_request_template.md` (et `CONTRIBUTING.md`) |
| Créer une issue de tâche | GitHub > Issues > New issue > « Tâche du planning » |

## 8. Guide de navigation et de maintenance

- **Nouveau service** (`make new-service`) : ajouter une ligne dans `CODEOWNERS`, l'ajouter à la matrice et aux filtres
  de `workflows/ci.yml` (`scripts/new-service.sh` rappelle CODEOWNERS en fin d'exécution, pas la CI).
- **Nouveau type de vérification** : d'abord un hook dans `.pre-commit-config.yaml` s'il est rapide, sinon un job CI.
- Échecs CI : onglet Actions de GitHub ; voir les pièges listés dans [workflows/README.md](workflows/README.md).

---
Liens : [README racine](../README.md) · [ISSUE_TEMPLATE/](ISSUE_TEMPLATE/README.md) · [workflows/](workflows/README.md) · [CONTRIBUTING.md](../CONTRIBUTING.md)
