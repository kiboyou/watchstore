<?php
/**
 * Tests unitaires de App\Catalog\ProductDocument : saisies GraphQL converties en champs conformes au
 * validateur $jsonSchema strict de catalog.products (data/databases/mongo/init/01_catalog_collection.js), sans MongoDB.
 *
 * Cas couverts : createProduct sans collectionName ni gender (formulaire du front) n'écrit pas ces champs à
 * null ; images converties en {object_key, role en minuscules, alt} et alt null omis ; updateProduct ignore null
 * sur un champ obligatoire et remet les valeurs par défaut de description, images et tags.
 * Lancement : vendor/bin/phpunit tests depuis services/catalog-service (extension mongodb requise pour UTCDateTime).
 */
declare(strict_types=1);

namespace App\Tests\Unit;

use App\Catalog\ProductDocument;
use MongoDB\BSON\UTCDateTime;
use PHPUnit\Framework\TestCase;

final class ProductDocumentTest extends TestCase
{
    /** @return array<string, mixed> */
    private static function input(): array
    {
        return ['sku' => 'SKU-1', 'name' => 'Montre test', 'brand' => 'Seiko', 'category' => 'AUTOMATIQUE',
                'priceCents' => 45000, 'launchDate' => '2026-01-15T00:00:00+00:00',
                'attributes' => ['calibre' => '4R35'],
                'images' => [['objectKey' => 'products/x/main.webp', 'role' => 'MAIN', 'alt' => null],
                             ['objectKey' => 'products/x/dial.webp', 'role' => 'DIAL', 'alt' => 'Cadran']]];
    }

    public function testChampsFacultatifsAbsentsNonEcrits(): void
    {
        $doc = ProductDocument::fromCreateInput(self::input() + ['collectionName' => null, 'gender' => null]);
        self::assertArrayNotHasKey('collection_name', $doc);
        self::assertArrayNotHasKey('gender', $doc);
        self::assertNotContains(null, $doc);
        self::assertSame('automatique', $doc['category']);
        self::assertSame('', $doc['description']);
        self::assertSame([], $doc['tags']);
        self::assertInstanceOf(UTCDateTime::class, $doc['launch_date']);

        $doc = ProductDocument::fromCreateInput(self::input() + ['collectionName' => 'Presage', 'gender' => 'HOMME']);
        self::assertSame('Presage', $doc['collection_name']);
        self::assertSame('homme', $doc['gender']);
    }

    public function testImagesAuFormatDuValidateur(): void
    {
        self::assertSame([
            ['object_key' => 'products/x/main.webp', 'role' => 'main'],
            ['object_key' => 'products/x/dial.webp', 'role' => 'dial', 'alt' => 'Cadran'],
        ], ProductDocument::fromCreateInput(self::input())['images']);
        self::assertSame([], ProductDocument::fromCreateInput(['images' => null] + self::input())['images']);
    }

    public function testMiseAJourSansNull(): void
    {
        self::assertSame(['price_cents' => 39000], ProductDocument::updateSet(['name' => null, 'priceCents' => 39000, 'expectedVersion' => 2]));
        self::assertSame(['description' => '', 'images' => [], 'tags' => []],
            ProductDocument::updateSet(['description' => null, 'images' => null, 'tags' => null, 'expectedVersion' => 2]));
        self::assertSame(['images' => [['object_key' => 'k', 'role' => 'side']]],
            ProductDocument::updateSet(['images' => [['objectKey' => 'k', 'role' => 'SIDE']], 'expectedVersion' => 2]));
    }
}
