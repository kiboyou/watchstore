# docs/adr/ : Architecture Decision Records

Une fiche par décision, au format demandé par le sujet (contexte, options, décision, conséquences).
Pour ajouter une décision : copier une fiche, prendre le numéro suivant, statut « Proposée », relecture en pull request.

| ADR                  | Décision                                                                        | Volet                | Statut                            |
| -------------------- | -------------------------------------------------------------------------------- | -------------------- | --------------------------------- |
| [ADR-001](adr-001.md) | PostgreSQL pour les commandes, le stock, le paiement et l'authentification       | Volet 1              | Acceptée                         |
| [ADR-002](adr-002.md) | MongoDB pour le catalogue de montres                                             | Volet 1              | Acceptée                         |
| [ADR-003](adr-003.md) | Un serveur PostgreSQL, un schéma et un rôle par service                        | Volet 1 et 3         | Acceptée                         |
| [ADR-004](adr-004.md) | Partitionnement des commandes par mois                                           | Volet 1              | Acceptée                         |
| [ADR-005](adr-005.md) | Delta Lake sur MinIO comme format de table                                       | Volet 2OSS           | Acceptée                         |
| [ADR-006](adr-006.md) | Catalogue de données déclaratif et versionné                                  | Volet 2              | Acceptée                         |
| [ADR-007](adr-007.md) | Architecture Kappa pragmatique plutôt que Lambda                                | Volet 2 et 4         | Acceptée                         |
| [ADR-008](adr-008.md) | PySpark et Delta Lake pour le traitement du lake                                 | Volet 2              | Acceptée                         |
| [ADR-009](adr-009.md) | Garantie exactly-once de bout en bout                                            | Volet 4              | Acceptée                         |
| [ADR-010](adr-010.md) | Architecture polyglotte : Python, PHP et TypeScript, reliés par des contrats    | Volet 3              | Acceptée                         |
| [ADR-011](adr-011.md) | Traefik comme API gateway                                                        | Volet 3              | Acceptée                         |
| [ADR-012](adr-012.md) | Saga orchestrée par le service Commandes et patterns de résilience             | Volet 3              | Acceptée                         |
| [ADR-013](adr-013.md) | JWT signé, RBAC, et service Auth en Python                                      | Transverse           | Acceptée (révisée)             |
| [ADR-014](adr-014.md) | Ordonnancement des traitements batch par cron                                    | Volet 2              | Proposée                         |
| [ADR-015](adr-015.md) | Pile d'observabilité et définition du statut « dégradé »                   | Volet 3 et 4         | Acceptée                         |
| [ADR-016](adr-016.md) | Catalogue en PHP avec un serveur GraphQL construit depuis le contrat             | Volet 1 et 3         | Acceptée                         |
| [ADR-017](adr-017.md) | SolidJS pour le front à cinq onglets                                            | Volet 3              | Acceptée                         |
| [ADR-018](adr-018.md) | Debezium pour publier les événements (outbox et change stream)                 | Volet 2 et 4         | Acceptée                         |
| [ADR-019](adr-019.md) | Un monorepo pour des microservices indépendants                                 | Transverse           | Acceptée                         |
| [ADR-020](adr-020.md) | Service Logs : collecte unique, stockage Loki, recherche sûre et audit chaîné | Volet 3 (transverse) | Acceptée                         |
| [ADR-021](adr-021.md) | Spark Structured Streaming pour le temps réel                                    | Volet 4              | Acceptée                         |
| [ADR-022](adr-022.md) | Arborescence du dépôt selon le découpage Market                               | Transverse           | Acceptée                         |

## 1. Présentation et rôle

Ce dossier garde la trace des **décisions d'architecture** de WatchStore : pourquoi PostgreSQL et MongoDB, pourquoi
Spark Structured Streaming, pourquoi une Saga orchestrée, pourquoi Traefik, Debezium, Delta Lake, un monorepo… Chaque fiche
répond à une question qui sera posée en soutenance ou par un nouveau développeur : « pourquoi ce choix plutôt qu'un
autre ? ». Le code dit **comment** ; l'ADR dit **pourquoi** et à quel prix.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  ADR["docs/adr/<br/>adr-001 … adr-022"]
  ADR -->|"données (1-6)"| DATA["data/databases/postgres, data/databases/mongo,<br/>data/lakehouse/ (Delta), catalogue de données"]
  ADR -->|"temps réel (7-9, 18, 21)"| RT["data/spark-streaming,<br/>data/kafka/connect (Debezium)"]
  ADR -->|"services (10-13, 16, 17)"| SVC["services/, libs/, gateway/traefik,<br/>ui/console/"]
  ADR -->|"exploitation (14, 15, 19, 20, 22)"| OPS["data/cron, observability/prometheus,<br/>observability/grafana, services/logs-service,<br/>organisation du dépôt"]
  FLUX["docs/FLUX.md"] -->|"cite"| ADR
  CODE["en-têtes du code<br/>(ex. ADR-009, ADR-018)"] -->|"cite"| ADR
```

- **Entrant** : cité par `docs/FLUX.md`, `docs/logging.md`, les README et les en-têtes de fichiers (ex. « ADR-020 »).
- **Sortant** : aucun ; une fiche renvoie au code qui applique la décision.

## 3. Structure détaillée

```
docs/adr/
├── README.md        index (ce fichier)
├── adr-001.md       PostgreSQL pour les données transactionnelles
├── …
├── adr-020.md       Service Logs : collecte unique, Loki, audit chaîné
├── adr-021.md       Spark Structured Streaming pour le temps réel
└── adr-022.md       Arborescence du dépôt selon le découpage Market
```

| Fichier                      | Rôle                                                                                                                                                                                                                  |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `README.md`                | Index : tableau ci-dessus (numéro, décision, volet du sujet, statut)                                                                                                                                                 |
| `adr-NNN.md` (22 fichiers) | Une décision. Structure identique : titre `# ADR-NNN : …`, **Statut**, **Volet**, puis `## Contexte`, `## Options` (tableau points forts / points faibles), `## Décision`, `## Conséquences` |

Statuts actuels : 20 « Acceptée », ADR-013 « Acceptée (révisée) », ADR-014 « Proposée ».

## 4. Fonctionnement technique et fonctionnel

- **Cycle de vie** : « Proposée » (en relecture) → « Acceptée » (fusionnée) ; une décision remplacée reste dans le
  dépôt et est marquée « révisée » ou « Remplacée par ADR-0xx ». On ne supprime pas une ADR.
- **Volets** : correspondance avec le sujet (Volet 1 bases de données, Volet 2 lake, Volet 3 API et sécurité,
  Volet 4 temps réel, Transverse).
- **Regroupements utiles** :
  - données : ADR-001 à 006 (PostgreSQL, MongoDB, schéma par service, partitions, Delta, catalogue de données) ;
  - flux : ADR-007 (Kappa), 008 (PySpark et Delta pour le lake), 009 (exactly-once), 018 (Debezium), 021 (Spark Structured
    Streaming) ;
  - services : ADR-010 (polyglotte), 011 (Traefik), 012 (Saga et résilience), 013 (JWT, RBAC), 016 (catalogue PHP
    GraphQL), 017 (SolidJS) ;
  - exploitation : ADR-014 (cron), 015 (observabilité, statut « dégradé »), 019 (monorepo), 020 (logs et audit), 022
    (arborescence Market).

## 5. Flux de données et interactions

Un ADR ne transporte pas de données. Son cycle passe par la revue de code :

```mermaid
sequenceDiagram
  participant Dev as Développeur
  participant PR as Pull request
  participant Rel as Relecteur (CODEOWNERS /docs/)
  Dev->>PR: copie d'une fiche, numéro suivant, statut « Proposée », ligne ajoutée à l'index
  Rel->>PR: relecture (options, conséquences)
  PR-->>Dev: fusion, statut passé à « Acceptée »
```

## 6. Démarrage et exécution

Rien à exécuter. Les fiches se lisent directement sur GitHub ou dans un éditeur Markdown.

## 7. Exemples pratiques

| Question                                                    | Fiche          |
| ----------------------------------------------------------- | -------------- |
| Pourquoi un schéma et un rôle PostgreSQL par service ?    | `adr-003.md` |
| Pourquoi les commandes sont-elles partitionnées par mois ? | `adr-004.md` |
| Comment est garanti l'exactly-once ?                        | `adr-009.md` |
| Pourquoi une Saga orchestrée plutôt que chorégraphiée ? | `adr-012.md` |
| Quand un service est-il « dégradé » ?                   | `adr-015.md` |
| Pourquoi l'outbox et Debezium ?                             | `adr-018.md` |

```bash
grep -l "Proposée" docs/adr/adr-*.md          # décisions encore en discussion
grep -rn "ADR-012" --include=*.py services/   # code qui applique une décision
```

## 8. Guide de navigation et de maintenance

- **Nouvelle décision** : copier `adr-022.md` en `adr-023.md`, garder les quatre sections, statut « Proposée », ajouter
  la ligne au tableau, ouvrir une pull request.
- **Décision révisée** : modifier la fiche en le signalant dans le statut (cas d'ADR-013) ou écrire une nouvelle fiche
  qui la remplace, et mettre à jour l'index.
- **Piège** : une ADR décrit l'intention au moment de la décision ; si le code a évolué depuis, `docs/FLUX.md` et le
  code font foi, et l'ADR doit être révisée.

---

Liens : [README parent](../README.md)
