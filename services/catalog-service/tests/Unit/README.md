# services/catalog-service/tests/Unit : tests unitaires PHPUnit du catalogue

## 1. Présentation et rôle

Tests unitaires du service catalog, sans aucun service externe (ni MongoDB, ni Redis, ni collecteur).
Ils vérifient les règles qui peuvent casser sans bruit : validation des attributs par gabarit, conversion
de l'adresse du collecteur de traces, label `handler` des métriques et calcul du prix promotionnel.
Espace de noms `App\Tests\Unit` (autoload-dev de `composer.json`).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  CI["CI GitHub, job php<br/>vendor/bin/phpunit tests"] --> T["tests/Unit"]
  DEV["Développeur<br/>composer test"] --> T
  T -->|"teste"| AT["src/Catalog/AttributeTemplates"]
  T -->|"teste"| R["src/Catalog/Resolvers::currentPrice"]
  T -->|"teste"| TR["src/Infra/Tracing::tracesEndpoint"]
  T -->|"teste"| HM["src/Infra/HttpMetrics::handlerLabel"]
  T -->|"lit"| C["contracts/catalog/attribute_templates.json"]
```

## 3. Structure détaillée

```
tests/Unit/
├── AttributeTemplatesTest.php
├── JwtVerifierTest.php
├── ProductDocumentTest.php
├── ProductQueryTest.php
├── ServiceHeadersTest.php
└── TelemetryTest.php
```

| Fichier | Rôle |
|---|---|
| `AttributeTemplatesTest.php` | Montre automatique complète acceptée ; montre connectée sans `autonomie_jours` refusée ; bracelet portant un `calibre` refusé. Lit le vrai fichier de gabarits du dépôt (`../../../../contracts/...`). |
| `JwtVerifierTest.php` | `JwtVerifier` de `libs/php/watchstore-common` avec une paire RSA générée : jeton complet accepté ; sans `exp` → `invalid_token` (règle Python) ; expiré → `expired_token` ; sans `roles` → `invalid_claims`. |
| `ProductDocumentTest.php` | `ProductDocument` : `collection_name`, `gender` et `alt` absents non écrits à `null` ; images `{object_key, role en minuscules}` ; `$set` de mise à jour sans `null`. |
| `ProductQueryTest.php` | `ProductQuery` : `NEWEST` décroissant, `RELEVANCE` sur le score texte, départage par `product_id` ; parcours de toutes les pages pour chaque tri (sans trou ni doublon, prix égaux compris) ; curseur d'un autre tri ou illisible refusé ; filtre. |
| `ServiceHeadersTest.php` | `Resolvers::serviceHeaders` : en-tête fourni par le contexte ; Auth injoignable → `ClientError` `DEPENDENCY_UNAVAILABLE`. |
| `TelemetryTest.php` | `tracesEndpoint` (4317 → 4318, autre port conservé, surcharge, adresse vide → `null`) ; `handlerLabel` (`/v1/catalog/items/{id}/images`, `none` hors route) ; `currentPrice` (30 % pendant la période, prix plein avant). |

## 4. Fonctionnement technique et fonctionnel

- Les tests lisent `contracts/` directement : un gabarit modifié dans le contrat est testé sans copie.
- `TelemetryTest` et `ProductDocumentTest` utilisent `MongoDB\BSON\UTCDateTime` : l'extension PHP `mongodb`
  est nécessaire ; `JwtVerifierTest` utilise `openssl`.
- Pas de bootstrap ni de `phpunit.xml` : PHPUnit est lancé sur le dossier `tests`.

## 5. Flux de données et interactions

Entrées : classes de `src/` (autoload Composer) et `contracts/catalog/attribute_templates.json`.
Sorties : rapport PHPUnit (code de sortie non nul en cas d'échec, ce qui fait échouer la CI).

## 6. Démarrage et exécution

Prérequis : PHP 8.3 avec les extensions `mongodb` et `redis` (comme la CI : `shivammathur/setup-php`).

```bash
cd services/catalog-service
composer install
vendor/bin/phpunit tests          # ou : composer test
```

Aucune variable d'environnement n'est requise. La CI lance ces tests quand `services/catalog-service/**`,
`libs/php/**`, `contracts/**` ou `data/databases/mongo/seed/**` change.

## 7. Exemples pratiques

```bash
vendor/bin/phpunit tests --filter testPromotionAppliqueeSeulementPendantSaPeriode
# OK (1 test, 2 assertions)
vendor/bin/phpunit tests
# OK (21 tests, …)
```

Ajouter un cas de gabarit :

```php
public function testQuartzSansPileRefusee(): void
{
    $errors = $this->t->validate('quartz', ['etancheite_m' => 50, 'diametre_mm' => 38, 'materiau_boitier' => 'acier']);
    self::assertContains('Attribut obligatoire manquant pour quartz : type_pile', $errors);
}
```

## 8. Guide de navigation et de maintenance

- Un nouveau test va dans ce dossier, classe `final` héritant de `PHPUnit\Framework\TestCase`, méthodes `test…`.
- Tester les fonctions pures (statiques) de préférence ; les accès MongoDB et HTTP ne sont pas simulés ici
  (les parcours complets sont dans `tests/e2e/` à la racine).
- Piège : modifier un message d'erreur de `AttributeTemplates` casse les assertions `assertContains`.

Liens : [README du service](../../README.md)
