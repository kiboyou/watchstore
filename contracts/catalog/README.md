# contracts/catalog/ : gabarits d'attributs des montres

## 1. Présentation et rôle

Ce dossier décrit, **par catégorie de produit**, les attributs techniques qu'une montre doit avoir
(`required`) et ceux qu'elle peut avoir (`optional`). C'est ce qui permet au catalogue MongoDB d'accueillir des
produits hétérogènes (automatique, quartz, connectée, bracelet) sans migration de schéma (ADR-002) : ajouter une
catégorie revient à ajouter un gabarit.

Le fichier est lu par le service **Catalogue** (PHP) avant chaque écriture d'un produit. Il ne contient aucune donnée
de produit : les montres d'exemple sont dans `data/databases/mongo/seed/02_exemples_produits.json`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  T["contracts/catalog/<br/>attribute_templates.json"] -->|"copié sous /contracts<br/>(services/catalog-service)"| AT["services/catalog-service<br/>src/Catalog/AttributeTemplates.php"]
  AT -->|"appelé par"| R["Resolvers.php<br/>createProduct, updateProduct"]
  R -->|"écrit si valide"| M[("MongoDB<br/>catalog.products")]
  F["Front<br/>ProductForm.tsx"] -->|"GraphQL mutation"| R
  V["data/databases/mongo/init/<br/>01_catalog_collection.js"] -.->|"validateur $jsonSchema<br/>(tronc commun)"| M
```

- **Entrant** : le service Catalogue (`ATTRIBUTE_TEMPLATES_PATH`, défaut `/contracts/catalog/attribute_templates.json`
  dans `services/catalog-service/config/services.yaml`), le test `services/catalog-service/tests/Unit/AttributeTemplatesTest.php`.
- **Sortant** : aucun (fichier de données statique).
- **Protocole** : fichier JSON copié dans l'image PHP (`COPY contracts /contracts`).

## 3. Structure détaillée

```
contracts/catalog/
├── README.md
└── attribute_templates.json
```

| Fichier | Rôle |
|---|---|
| `attribute_templates.json` | Un gabarit par catégorie : liste des attributs obligatoires et facultatifs. Fichier JSON (pas de commentaire possible) : la clé `_comment` sert de commentaire et est retirée au chargement (`unset($data['_comment'])`). Non généré. |

Contenu, clé par clé :

| Clé (catégorie) | `required` | `optional` |
|---|---|---|
| `automatique` | `calibre`, `reserve_marche_h`, `etancheite_m`, `diametre_mm`, `materiau_boitier` | `verre`, `bracelet`, `fond_transparent`, `complications` |
| `quartz` | `type_pile`, `etancheite_m`, `diametre_mm`, `materiau_boitier` | `verre`, `bracelet` |
| `connectee` | `autonomie_jours`, `os`, `capteurs`, `compatibilite` | `etancheite_atm`, `ecran`, `nfc` |
| `bracelet` | `largeur_mm`, `matiere` | `boucle`, `couleur` |
| `_comment` | texte libre, ignoré par le code | |

Les clés de catégorie (minuscules) correspondent aux valeurs de l'enum GraphQL `Category`
(`AUTOMATIQUE`, `QUARTZ`, `CONNECTEE`, `BRACELET`, dans `contracts/graphql/catalog.v1.graphql`) ; les noms d'attributs
sont en `snake_case`.

## 4. Fonctionnement technique et fonctionnel

`App\Catalog\AttributeTemplates::validate(string $category, array $attributes)` renvoie une liste d'erreurs en
français, vide si tout est valide :

1. catégorie absente du fichier : `Catégorie inconnue : <catégorie>` ;
2. pour chaque attribut `required` absent : `Attribut obligatoire manquant pour <catégorie> : <attribut>` ;
3. pour chaque attribut fourni qui n'est ni `required` ni `optional` : `Attribut non prévu pour <catégorie> : <attribut>`.

Si la liste n'est pas vide, le résolveur (`createProduct`, `updateProduct`) renvoie l'erreur GraphQL
`VALIDATION_FAILED`. Le validateur MongoDB (`data/databases/mongo/init/01_catalog_collection.js`) n'impose que le tronc commun
(identifiant, prix, catégorie...) : le contrôle des attributs par catégorie est **applicatif**.

Les types des attributs (nombre, texte, liste) ne sont pas décrits ici : seuls les noms le sont. Les types exposés
au front sont ceux des types GraphQL `AutomaticAttributes`, `QuartzAttributes`, `SmartAttributes`, `StrapAttributes`.

## 5. Flux de données et interactions

```mermaid
sequenceDiagram
  participant FE as Front (ProductForm)
  participant CAT as Catalog (PHP)
  participant AT as AttributeTemplates
  participant DB as MongoDB
  FE->>CAT: mutation createProduct(input: {category, attributes...})
  CAT->>AT: validate(category, attributes)
  alt erreurs
    AT-->>CAT: ["Attribut obligatoire manquant ..."]
    CAT-->>FE: errors[].extensions.code = VALIDATION_FAILED
  else valide
    AT-->>CAT: []
    CAT->>DB: insert catalog.products
    CAT-->>FE: ProductPayload
  end
```

## 6. Démarrage et exécution

Rien à lancer : le fichier est copié dans l'image du catalogue à sa construction. Après une modification,
reconstruire le service : `make restart s=catalog` (ou `docker compose up -d --build catalog`).

| Variable | Rôle | Défaut |
|---|---|---|
| `ATTRIBUTE_TEMPLATES_PATH` | Chemin du fichier dans le conteneur du catalogue (`services/catalog-service/config/services.yaml`) | `/contracts/catalog/attribute_templates.json` |

## 7. Exemples pratiques

```bash
# Lire le gabarit d'une catégorie
python3 -c "import json; print(json.load(open('contracts/catalog/attribute_templates.json'))['connectee'])"
# {'required': ['autonomie_jours', 'os', 'capteurs', 'compatibilite'], 'optional': ['etancheite_atm', 'ecran', 'nfc']}

# Tester la validation (tests PHP du catalogue, qui lisent le vrai fichier)
cd services/catalog-service && vendor/bin/phpunit tests/Unit/AttributeTemplatesTest.php
```

Une mutation `createProduct` d'une montre `QUARTZ` sans `type_pile` renvoie une erreur `VALIDATION_FAILED`
contenant `Attribut obligatoire manquant pour quartz : type_pile`.

| Je veux… | Fichier |
|---|---|
| Savoir quels attributs saisir pour une catégorie | `attribute_templates.json` |
| Voir le code qui valide | `services/catalog-service/src/Catalog/AttributeTemplates.php` |
| Voir les champs affichés dans le formulaire | `ui/console/src/components/ProductForm.tsx` |

## 8. Guide de navigation et de maintenance

- **Ajouter un attribut facultatif** : l'ajouter dans `optional` de la catégorie, puis dans le type d'attributs
  GraphQL correspondant (`contracts/graphql/catalog.v1.graphql`) et dans le formulaire du front.
- **Rendre un attribut obligatoire** : attention, les produits existants qui ne l'ont pas échoueront à leur prochaine
  mise à jour ; vérifier aussi `data/databases/mongo/seed/02_exemples_produits.json` (sinon le test PHP ou `seed-catalog` peut
  diverger).
- **Ajouter une catégorie** : nouvelle clé ici, valeur dans l'enum `Category` et type dans l'union `ProductAttributes`
  du GraphQL, validateur MongoDB (`data/databases/mongo/init/01_catalog_collection.js`, enum des catégories), formulaire du front.
- **Logs** : `docker compose logs catalog` ou Grafana/Loki `{service="catalog"}` ; une erreur de lecture du JSON
  (`JSON_THROW_ON_ERROR`) empêche le catalogue de répondre.
- La clé `_comment` désigne le code qui applique le gabarit : `services/catalog-service/src/Catalog/AttributeTemplates.php`
  (validation en PHP, avant chaque écriture).

---
Liens : [README parent](../README.md)
