# services/catalog-service/src/GraphQL : schéma construit depuis le contrat

## 1. Présentation et rôle

Ce dossier fait le lien entre le contrat GraphQL et le code :

- `SchemaFactory` construit le schéma exécutable **à partir du fichier SDL** `contracts/graphql/catalog.v1.graphql`
  (contract-first strict, ADR-016) et applique la directive `@auth(roles: [...])` à chaque champ ;
- `ClientError` est l'erreur métier renvoyée au client avec un code stable dans `extensions.code`.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  SDL["contracts/graphql/catalog.v1.graphql<br/>(copié sous /contracts)"] -->|"fichier"| SF["SchemaFactory"]
  GC["Controller/GraphQLController"] -->|"build()"| SF
  SF -->|"map()"| RES["Catalog/Resolvers"]
  SF -->|"requireRole()"| JWT["JwtVerifier (libs/php)"]
  RES -->|"throw"| CE["ClientError"]
  SF -->|"throw FORBIDDEN"| CE
  CE -->|"errors[].extensions.code"| CLIENT["Front, Orders"]
```

## 3. Structure détaillée

```
GraphQL/
├── ClientError.php
└── SchemaFactory.php
```

| Fichier | Rôle |
|---|---|
| `SchemaFactory.php` | `BuildSchema::build()` sur le SDL ; `resolveType` de l'union `ProductAttributes` ; `resolveField` des types `*Attributes` (snake_case) ; enveloppe de contrôle de rôle pour chaque champ annoté `@auth`. |
| `ClientError.php` | `UserError` + `ProvidesExtensions` : message montré au client et `extensions` (code). |

## 4. Fonctionnement technique et fonctionnel

Pour chaque champ de chaque type objet (hors introspection `__*`) :

1. lecture des rôles de la directive `@auth` (enum en minuscules : `admin`, `catalog_manager`…) ;
2. choix du résolveur : celui de `Resolvers::map()`, sinon le résolveur existant du champ, sinon lecture de
   la clé de même nom ;
3. si le champ est protégé, le résolveur est enveloppé : `JwtVerifier::requireRole(principal, rôles, null,
   'GRAPHQL', 'Type.champ')` ; un refus lève `ClientError('Accès refusé', code FORBIDDEN)`.

Le refus est journalisé par `JwtVerifier` (`access_denied`, `category=audit`, `path=Mutation.createProduct`…).
Le scope n'est pas exigé (argument `null`) : un compte technique passe avec son seul rôle `service_account`.

Codes d'erreur du contrat : `UNAUTHENTICATED` (contrôleur), `FORBIDDEN`, `NOT_FOUND`, `VALIDATION_FAILED`,
`PRODUCT_HAS_ORDERS`, `VERSION_CONFLICT`. Toute autre exception devient « Internal server error ».

## 5. Flux de données et interactions

1. `GraphQLController` appelle `build()` à **chaque requête** (le SDL est relu, pas de cache).
2. graphql-php valide la requête contre le schéma, puis appelle les résolveurs enveloppés.
3. Un champ refusé vaut `null` dans `data` et ajoute une entrée dans `errors` ; les autres champs répondent.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `CONTRACT_SDL_PATH` | chemin du SDL | `/contracts/graphql/catalog.v1.graphql` |

Le fichier est copié dans l'image (`COPY contracts /contracts`) : modifier le contrat demande
`make restart s=catalog`. La CI valide le contrat (`ci/validate_contracts.py`) et détecte les
changements incompatibles (`graphql-inspector diff`).

## 7. Exemples pratiques

Un analyste qui demande le stock et tente une mutation :

```graphql
{ product(productId: "WS-000001") { name totalAvailable } }
# analyst : autorisé → {"data":{"product":{"name":"…","totalAvailable":12}}}
mutation { archiveProduct(productId: "WS-000001") { product { status } } }
# analyst : {"errors":[{"message":"Accès refusé","extensions":{"code":"FORBIDDEN"},…}],"data":null}
```

Un compte technique (`svc-orders`) qui demande `stock` : `FORBIDDEN` sur ce champ (service_account absent de
la liste), le reste du produit est renvoyé.

| Pour… | Ouvrir |
|---|---|
| changer les rôles d'un champ | le contrat (`@auth`), pas le PHP |
| un nouveau code d'erreur | en-tête du contrat + `ClientError` levée dans `Resolvers` |

## 8. Guide de navigation et de maintenance

- Ne jamais déclarer de type GraphQL en PHP : modifier le contrat.
- Une nouvelle union doit recevoir son `resolveType` ici (comme `ProductAttributes`).
- Piège : un champ sans `@auth` dans le contrat n'est **pas** protégé ; seuls les champs de `Query`,
  `Mutation` et `Product.stock` / `Product.totalAvailable` le sont aujourd'hui.
- Piège : les rôles sont comparés en minuscules ; le contrat les écrit en majuscules (enum `Role`).

Liens : [README parent](../README.md) · [README du service](../../README.md)
