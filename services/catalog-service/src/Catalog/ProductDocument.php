<?php
/**
 * Conversion des saisies GraphQL (camelCase, enums en majuscules) en champs du document MongoDB
 * catalog.products (snake_case, enums en minuscules), conforme au validateur $jsonSchema strict
 * (data/databases/mongo/init/01_catalog_collection.js).
 *
 * Entrées : CreateProductInput ou UpdateProductInput du contrat contracts/graphql/catalog.v1.graphql.
 * Sorties : le document à insérer (sans product_id ni champs techniques) ou le $set d'une mise à jour.
 * Règles : un champ facultatif absent ou null n'est pas écrit (le validateur refuse null pour
 *   collection_name, gender, images[].alt) ; images {objectKey, role, alt} → {object_key, role en
 *   minuscules, alt} ; en mise à jour, null sur un champ obligatoire (name, priceCents, attributes) est
 *   ignoré et null sur description, images ou tags remet la valeur par défaut ('' ou liste vide).
 * Utilisé par Resolvers::create et Resolvers::update ; testé par tests/Unit/ProductDocumentTest.php.
 */
declare(strict_types=1);

namespace App\Catalog;

use MongoDB\BSON\UTCDateTime;

final class ProductDocument
{
    /**
     * Document de createProduct (product_id, created_at, updated_at, version et promotion sont ajoutés ailleurs).
     *
     * @param array<string, mixed> $in
     * @return array<string, mixed>
     */
    public static function fromCreateInput(array $in): array
    {
        $doc = ['sku' => $in['sku'], 'name' => $in['name'], 'brand' => $in['brand']];
        if (isset($in['collectionName'])) { $doc['collection_name'] = $in['collectionName']; }
        $doc['category'] = strtolower($in['category']);
        if (isset($in['gender'])) { $doc['gender'] = strtolower($in['gender']); }
        return $doc + [
            'price_cents' => $in['priceCents'], 'currency' => 'EUR', 'status' => 'active',
            'launch_date' => new UTCDateTime(strtotime($in['launchDate']) * 1000),
            'description' => $in['description'] ?? '', 'images' => self::images($in['images'] ?? null),
            'attributes' => $in['attributes'], 'tags' => $in['tags'] ?? [],
        ];
    }

    /**
     * Champs à poser ($set) pour updateProduct ; seuls les champs présents dans la saisie sont modifiés.
     *
     * @param array<string, mixed> $in
     * @return array<string, mixed>
     */
    public static function updateSet(array $in): array
    {
        $set = [];
        foreach (['name' => 'name', 'priceCents' => 'price_cents', 'attributes' => 'attributes'] as $gql => $mongo) {
            if (isset($in[$gql])) { $set[$mongo] = $in[$gql]; }
        }
        if (array_key_exists('description', $in)) { $set['description'] = $in['description'] ?? ''; }
        if (array_key_exists('images', $in)) { $set['images'] = self::images($in['images']); }
        if (array_key_exists('tags', $in)) { $set['tags'] = $in['tags'] ?? []; }
        return $set;
    }

    /**
     * @param list<array<string, mixed>>|null $images ImageInput du contrat
     * @return list<array<string, string>>
     */
    public static function images(?array $images): array
    {
        return array_map(function (array $i): array {
            $img = ['object_key' => (string) $i['objectKey'], 'role' => strtolower((string) $i['role'])];
            if (isset($i['alt'])) { $img['alt'] = (string) $i['alt']; }
            return $img;
        }, array_values($images ?? []));
    }
}
