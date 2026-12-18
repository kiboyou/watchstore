# docs/planning/ : planning de l'équipe

## 1. Présentation et rôle

Ce dossier contient le **planning du projet** : quatre semaines (du lundi 02/11/2026 au vendredi 27/11/2026) pour deux
personnes, P1 et P2. Il fixe la répartition des volets du sujet, les jalons hebdomadaires, la liste des tâches
(identifiants `Txx`, priorités Must / Should / Could, charge en jours, dépendances) et les conventions de branche.

Il ne contient aucun code ; il sert à piloter le travail et à préparer la soutenance.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  P["docs/planning/<br/>PLANNING.md + .xlsx"] -->|"répartition P1 / P2"| CO[".github/CODEOWNERS"]
  P -->|"identifiant Txx"| IT[".github/ISSUE_TEMPLATE/tache.md"]
  P -->|"branches feat/Txx-..."| CT["CONTRIBUTING.md"]
  P -->|"jalons : fusion develop → main"| CI[".github/workflows/ci.yml"]
```

- **Entrant** : cité par `.github/CODEOWNERS` (« voir docs/planning »), le modèle d'issue « Tâche du planning ».
- **Sortant** : renvoie vers `CONTRIBUTING.md` et vers les dossiers de code de chaque personne.

## 3. Structure détaillée

```
docs/planning/
├── README.md
├── PLANNING.md
└── WatchStore_Planning_2_personnes.xlsx
```

| Fichier | Rôle | Quand le lire |
|---|---|---|
| `PLANNING.md` | Planning de référence : point de départ, répartition (P1 volets 1 et 3, P2 volets 2 et 4 + Docker, observabilité, logs), jalons J1 à J5, tâches par semaine (S1 faire tourner, S2 compléter le cœur, S3 données, lake et logs, S4 finitions et soutenance), hors périmètre, hypothèses, conventions | En début de semaine, avant de prendre une tâche |
| `WatchStore_Planning_2_personnes.xlsx` | Suivi quotidien (statut, avancement, charge). Feuilles : « Lisez-moi », « Équipe », « Tâches », « Charge », « Jalons ». Binaire, non modifié par les outils du dépôt | Chaque jour, pour mettre à jour l'avancement |

## 4. Fonctionnement technique et fonctionnel

- **Priorités** : Must = preuve exigée par le sujet ; Should = utile si le Must de la semaine est fini ; Could = s'il
  reste du temps. En cas de retard, on abandonne les Could, puis les Should, jamais un Must.
- **Jalons** (démonstration le vendredi, puis fusion de `develop` dans `main`) : J1 06/11 le projet tourne, J2 13/11 le
  cœur est complet, J3 20/11 données et logs, J4 25/11 gel des fonctionnalités, J5 27/11 prêt pour la soutenance.
- **Frontière P1 / P2** : les contrats (API et événements Kafka).

## 5. Flux de données et interactions

```mermaid
flowchart LR
  T["Tâche Txx<br/>(PLANNING.md)"] --> I["Issue « Tâche du planning »"]
  I --> B["Branche feat/Txx-..."]
  B --> PR["Pull request vers develop<br/>(CI)"]
  PR --> X["Suivi .xlsx mis à jour"]
  PR --> J["Démonstration du vendredi<br/>develop → main"]
```

## 6. Démarrage et exécution

Rien à exécuter. Le `.xlsx` s'ouvre avec LibreOffice Calc ou Excel.

## 7. Exemples pratiques

```bash
grep -n "| T0" docs/planning/PLANNING.md      # tâches de la semaine 1
grep -n "Must" docs/planning/PLANNING.md | wc -l
git switch -c feat/T08-orders-statut develop # convention de branche citée dans PLANNING.md
```

| Je cherche… | Où |
|---|---|
| Qui est responsable d'un dossier | `PLANNING.md`, « Répartition » (et `.github/CODEOWNERS`) |
| Ce qui doit être démontré vendredi | `PLANNING.md`, « Jalons » |
| La charge restante | `.xlsx`, feuille « Charge » |

## 8. Guide de navigation et de maintenance

- **Nouvelle tâche** : ligne dans la semaine concernée de `PLANNING.md` (ID suivant, qui, critère de fin, dépendances,
  priorité, charge) et dans la feuille « Tâches » du `.xlsx`.
- **Retard** : réviser les charges au vendredi (section « Hypothèses ») et déclasser des Could/Should.
- **Piège** : les deux fichiers doivent rester cohérents ; `PLANNING.md` fait référence pour le contenu, le `.xlsx`
  pour l'avancement.

---
Liens : [README parent](../README.md)
