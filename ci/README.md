# ci/ : validation des contrats

## 1. Présentation et rôle

Ce dossier, à la racine du dépôt (découpage Market : `ci/` à côté de `services/`, `data/`...), contient
`validate_contracts.py`, le garde-fou du principe **contract-first** : avant tout build ou test,
chaque contrat de `contracts/` doit être syntaxiquement et sémantiquement valide. Un contrat cassé arrête la CI (job
`contracts-and-secrets`), dont dépendent les jobs `python`, `php` et `front`.

Le même script est lancé à trois endroits : la CI GitHub Actions, `make test` et le hook pre-commit
`validate-contracts`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  GH["GitHub Actions<br/>job contracts-and-secrets"] --> V["validate_contracts.py"]
  MK["make test"] --> V
  PC["pre-commit<br/>hook validate-contracts"] --> V
  V -->|"lecture"| OA["contracts/openapi/*.yaml"]
  V -->|"lecture"| GQ["contracts/graphql/*.graphql"]
  V -->|"lecture"| JS["contracts/**/*.json"]
  V -->|"code retour 0 ou 1"| GH
  GH -->|"needs"| J["jobs python, php, front"]
```

| Sens | Avec | Mode |
|---|---|---|
| Entrant | `.github/workflows/ci.yml`, `Makefile` (`test`), `.pre-commit-config.yaml` | exécution depuis la racine du dépôt |
| Sortant | fichiers `contracts/openapi/*.yaml`, `contracts/graphql/*.graphql`, `contracts/**/*.json` | lecture seule (chemins relatifs : lancer depuis la racine) |

## 3. Structure détaillée

```
ci/
├── README.md
└── validate_contracts.py
```

| Fichier | Rôle |
|---|---|
| `validate_contracts.py` | Script autonome (aucune fonction exportée). **Point d'entrée** : `python ci/validate_contracts.py`. |

## 4. Fonctionnement technique et fonctionnel

| Contrats | Bibliothèque | Contrôle |
|---|---|---|
| `contracts/openapi/*.yaml` (triés) | `pyyaml` + `openapi-spec-validator` (`validate`) | Document OpenAPI 3.1 conforme : structure, `$ref` résolus, schémas valides |
| `contracts/graphql/*.graphql` | `graphql-core` (`build_schema`) | SDL analysable et cohérent (types définis, directive `@auth` déclarée...) |
| `contracts/**/*.json` (triés) avec `$schema` : `events/event_envelope.schema.json`, `logs/log_record.schema.json` | `json` + `jsonschema` (`validator_for(doc).check_schema(doc)`) | JSON Schema valide pour le brouillon déclaré par `$schema` (2020-12) : mots-clés et types conformes au méta-schéma |
| `contracts/**/*.json` sans `$schema` : `catalog/attribute_templates.json` | `json.load` | JSON analysable (la structure des gabarits est contrôlée par le service Catalogue) |

- Chaque erreur est attrapée (`except Exception`) : le script continue pour lister **toutes** les erreurs, puis sort
  avec le code 1 s'il y en a eu au moins une.
- Les schémas JSON sont vérifiés en tant que schémas (méta-schéma), pas contre des exemples d'événements ou de
  logs : la conformité des messages produits reste du ressort des tests des services.
- La compatibilité ascendante du GraphQL n'est pas vérifiée ici mais par une autre étape du même job CI
  (`@graphql-inspector/cli diff` contre la branche cible, sur les pull requests).
- La conformité du code aux contrats est vérifiée ailleurs : modèles Pydantic régénérés et comparés (job `python`),
  types TypeScript générés puis `tsc` (job `front`).

## 5. Flux de données et interactions

```
contracts/openapi/auth.v1.yaml ──yaml.safe_load──► validate() ──► "OK  contracts/openapi/auth.v1.yaml"
...
contracts/graphql/catalog.v1.graphql ──read──► build_schema() ──► "OK  contracts/graphql/catalog.v1.graphql"
contracts/events/event_envelope.schema.json ──json.load──► check_schema() ──► "OK  ... (JSON Schema)"
                                                     erreur ──► "ERR <fichier> : <message>"  →  exit 1
```

Aucune écriture, aucun accès réseau.

## 6. Démarrage et exécution

Prérequis : Python 3 et `pip install openapi-spec-validator graphql-core pyyaml jsonschema` (dépendances installées par la CI et
par pre-commit dans son environnement isolé). Aucune variable d'environnement.

| Variable | Rôle | Défaut |
|---|---|---|
| (aucune) | Le script ne lit que des fichiers, chemins relatifs à la racine | aucun |

```bash
python ci/validate_contracts.py     # depuis la racine du dépôt
make test                                 # tests Python puis ce script
pre-commit run validate-contracts --all-files
```

## 7. Exemples pratiques

Sortie normale :

```
OK  contracts/openapi/auth.v1.yaml
OK  contracts/openapi/dashboard.v1.yaml
OK  contracts/openapi/inventory.v1.yaml
OK  contracts/openapi/logs.v1.yaml
OK  contracts/openapi/orders.v1.yaml
OK  contracts/openapi/payments.v1.yaml
OK  contracts/openapi/shop.v1.yaml
OK  contracts/graphql/catalog.v1.graphql
OK  contracts/catalog/attribute_templates.json (JSON)
OK  contracts/events/event_envelope.schema.json (JSON Schema)
OK  contracts/logs/log_record.schema.json (JSON Schema)
```

Contrat cassé (ex. type GraphQL inconnu) :

```
ERR contracts/graphql/catalog.v1.graphql : Unknown type 'Prodcut'.
$ echo $?
1
```

Schéma JSON invalide (ex. `"type": 5`) :

```
ERR contracts/events/event_envelope.schema.json : 5 is not valid under any of the given schemas
```

## 8. Guide de navigation et de maintenance

- **Nouveau type de contrat** : ajouter une boucle `glob` sur le même modèle, et sa bibliothèque aux `pip install`
  de `.github/workflows/ci.yml` et aux `additional_dependencies` du hook dans `.pre-commit-config.yaml`
  (`jsonschema` y figure pour les schémas JSON).
- **Nouveau schéma JSON** : rien à faire ici, tout `contracts/**/*.json` est pris ; déclarer `$schema` pour qu'il
  soit vérifié comme JSON Schema.
- **Nouveau contrat OpenAPI** : rien à faire ici, le motif `contracts/openapi/*.yaml` le prend automatiquement.
- Piège : lancé depuis un autre dossier, le script ne trouve aucun fichier et répond « succès » sans rien vérifier.
- Le nom du job CI qui l'exécute : `contracts-and-secrets` (voir [.github/workflows/README.md](../.github/workflows/README.md)).

---
Liens : [README racine](../README.md) · [contracts/](../contracts/README.md) · [workflows](../.github/workflows/README.md)
