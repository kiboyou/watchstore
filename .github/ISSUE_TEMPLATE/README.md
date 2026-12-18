# .github/ISSUE_TEMPLATE/ : modèle d'issue « Tâche du planning »

## 1. Présentation et rôle

Ce dossier contient les modèles proposés par GitHub quand on clique sur « New issue ». Il n'y en a qu'un :
`tache.md`, qui transforme une ligne du planning (`docs/planning/PLANNING.md`, tableur
`WatchStore_Planning_2_personnes.xlsx`) en issue suivie. Chaque issue correspond à une branche de travail
(`feat/T17-...`) et à une pull request, selon `CONTRIBUTING.md`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  PL["docs/planning/PLANNING.md<br/>tâches T01..Tnn"] --> IS["Issue GitHub<br/>(modèle tache.md)"]
  IS --> BR["branche feat/Tnn-..."]
  BR --> PR["Pull request<br/>(pull_request_template.md)"]
  PR --> CI["CI .github/workflows/ci.yml"]
  PR --> CO["Relecture CODEOWNERS"]
```

Aucun lien technique avec la pile : c'est un outil d'organisation lu par l'interface de GitHub.

## 3. Structure détaillée

```
.github/ISSUE_TEMPLATE/
├── README.md
└── tache.md
```

| Fichier | Rôle |
|---|---|
| `tache.md` | Modèle « Tâche du planning ». En-tête YAML (front-matter) lu par GitHub, puis corps Markdown pré-rempli. |

Front-matter de `tache.md` :

| Clé | Valeur | Effet dans GitHub |
|---|---|---|
| `name` | `Tâche du planning` | Nom du modèle dans le sélecteur |
| `about` | `Une tâche du planning sur 4 semaines` | Description dans le sélecteur |
| `title` | `"T__ : "` | Titre pré-rempli, à compléter avec le numéro et l'intitulé |
| `labels` | `tache` | Étiquette posée automatiquement (doit exister dans le dépôt) |

Corps : `Semaine`, `Rôle`, `Priorité` (Must / Should / Could), `Dépend de`, `Livrable et définition de fini`.

## 4. Fonctionnement technique et fonctionnel

GitHub détecte tout fichier `.md` (ou `.yml` de formulaire) de ce dossier sur la branche par défaut. Les priorités
reprennent la règle du planning : on abandonne d'abord les Could, puis les Should, jamais un Must. La définition de
fini détaillée est dans `pull_request_template.md` et `CONTRIBUTING.md`.

## 5. Flux de données et interactions

Planning → issue (ce modèle) → branche → pull request (modèle de PR, relecteurs CODEOWNERS) → CI → fusion dans
`develop` → jalon du vendredi fusionné dans `main`.

## 6. Démarrage et exécution

Rien à lancer : le modèle apparaît dans GitHub dès que le dossier est sur la branche par défaut (`main`).

| Variable | Rôle | Défaut |
|---|---|---|
| (aucune) | — | — |

## 7. Exemples pratiques

Issue créée avec le modèle :

```
Titre : T17 : compensation de la Saga si le paiement est refusé
**Semaine** : S2   **Rôle** : P1   **Priorité** : Must
**Dépend de** : T09
**Livrable et définition de fini** : 402 + stock rendu, test e2e vert
```

Branche associée : `feat/T17-orders-saga` ; commit `feat(orders): compensation de la Saga si le paiement est refusé`.

## 8. Guide de navigation et de maintenance

- **Nouveau modèle** (ex. anomalie) : ajouter un fichier `bug.md` avec son front-matter `name/about/title/labels`.
- **Modifier les champs** : éditer `tache.md` (garder le front-matter valide, entre deux lignes `---`).
- Le label `tache` doit exister dans les paramètres du dépôt, sinon GitHub l'ignore.

---
Liens : [README parent](../README.md) · [workflows/](../workflows/README.md)
