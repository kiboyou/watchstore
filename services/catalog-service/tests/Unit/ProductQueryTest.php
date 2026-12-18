<?php
/**
 * Tests unitaires de App\Catalog\ProductQuery (tri, curseur, condition keyset de products), sans MongoDB.
 *
 * Cas couverts : NEWEST trie les plus récents d'abord ; RELEVANCE suit le score texte seulement avec search ;
 * un tri par prix est départagé par product_id ; la condition « après le curseur » reprend juste après le
 * dernier élément, y compris quand plusieurs produits ont le même prix (simulation en PHP de l'ordre MongoDB) ;
 * un curseur d'un autre tri ou illisible est refusé ; le filtre ne contient pas la condition de curseur.
 * Lancement : vendor/bin/phpunit tests depuis services/catalog-service.
 */
declare(strict_types=1);

namespace App\Tests\Unit;

use App\Catalog\ProductQuery;
use PHPUnit\Framework\TestCase;

final class ProductQueryTest extends TestCase
{
    public function testNewestEtRelevanceSansRecherche(): void
    {
        $newest = ProductQuery::sortKey('NEWEST', false);
        self::assertSame(['product_id' => -1], ProductQuery::mongoSort($newest));
        self::assertSame($newest, ProductQuery::sortKey('RELEVANCE', false));
        self::assertSame(['product_id' => ['$lt' => 'WS-000010']], ProductQuery::after($newest, 'WS-000010', 'WS-000010'));
    }

    public function testRelevanceAvecRechercheSuitLeScore(): void
    {
        $key = ProductQuery::sortKey('RELEVANCE', true);
        self::assertSame([ProductQuery::SCORE => -1, 'product_id' => 1], ProductQuery::mongoSort($key));
    }

    public function testTriParPrixDepartageParProductId(): void
    {
        $key = ProductQuery::sortKey('PRICE_DESC', false);
        self::assertSame(['price_cents' => -1, 'product_id' => 1], ProductQuery::mongoSort($key));
        self::assertSame(['$or' => [
            ['price_cents' => ['$lt' => 45000]],
            ['price_cents' => 45000, 'product_id' => ['$gt' => 'WS-000003']],
        ]], ProductQuery::after($key, 45000, 'WS-000003'));
    }

    /** Parcourt toutes les pages de 2 et vérifie qu'aucun produit n'est perdu ni répété. */
    public function testPagesSuccessivesSansTrouNiDoublon(): void
    {
        $products = [
            ['product_id' => 'WS-000001', 'price_cents' => 300, 'name' => 'C'],
            ['product_id' => 'WS-000002', 'price_cents' => 100, 'name' => 'A'],
            ['product_id' => 'WS-000003', 'price_cents' => 300, 'name' => 'B'],
            ['product_id' => 'WS-000004', 'price_cents' => 200, 'name' => 'A'],
            ['product_id' => 'WS-000005', 'price_cents' => 300, 'name' => 'D'],
        ];
        foreach (['PRICE_ASC', 'PRICE_DESC', 'NAME_ASC', 'NEWEST'] as $sort) {
            $key = ProductQuery::sortKey($sort, false);
            $all = self::sorted($products, $key);
            $seen = [];
            $after = null;
            do {
                $page = array_slice(array_values(array_filter($all, fn ($p) => $after === null || self::isAfter($p, $key, $after))), 0, 2);
                foreach ($page as $p) { $seen[] = $p['product_id']; }
                $after = $page ? ProductQuery::decodeCursor(ProductQuery::encodeCursor($key, end($page)), $key) : null;
            } while ($page);
            self::assertSame(array_column($all, 'product_id'), $seen, $sort);
        }
        self::assertSame(['WS-000005', 'WS-000004', 'WS-000003', 'WS-000002', 'WS-000001'],
            array_column(self::sorted($products, ProductQuery::sortKey('NEWEST', false)), 'product_id'));
    }

    public function testCurseurDUnAutreTriOuIllisibleRefuse(): void
    {
        $cursor = ProductQuery::encodeCursor(ProductQuery::sortKey('PRICE_ASC', false), ['product_id' => 'WS-000001', 'price_cents' => 100]);
        self::assertSame([100, 'WS-000001'], ProductQuery::decodeCursor($cursor, ProductQuery::sortKey('PRICE_DESC', false)));
        foreach ([[$cursor, 'NAME_ASC'], ['pas-du-base64!', 'NEWEST'], [base64_encode('WS-000001'), 'NEWEST']] as [$c, $sort]) {
            try {
                ProductQuery::decodeCursor($c, ProductQuery::sortKey($sort, false));
                self::fail("Curseur accepté : $c");
            } catch (\InvalidArgumentException) {
                self::addToAssertionCount(1);
            }
        }
    }

    public function testFiltre(): void
    {
        self::assertSame(['category' => 'automatique', 'status' => 'active', 'price_cents' => ['$lte' => 50000],
                          '$text' => ['$search' => 'plongée', '$language' => 'french']],
            ProductQuery::filter(['category' => 'AUTOMATIQUE', 'status' => 'ACTIVE', 'maxPriceCents' => 50000, 'search' => 'plongée']));
    }

    /**
     * Ordre de ProductQuery::mongoSort, appliqué en PHP.
     *
     * @param list<array<string, mixed>> $rows
     * @param array{field: string, dir: int} $key
     * @return list<array<string, mixed>>
     */
    private static function sorted(array $rows, array $key): array
    {
        usort($rows, function ($a, $b) use ($key) {
            foreach (ProductQuery::mongoSort($key) as $f => $dir) {
                if (($c = $a[$f] <=> $b[$f]) !== 0) { return $c * $dir; }
            }
            return 0;
        });
        return $rows;
    }

    /**
     * Évalue en PHP la condition MongoDB de ProductQuery::after (opérateurs $gt, $lt, $or, égalité).
     *
     * @param array<string, mixed> $row
     * @param array{field: string, dir: int} $key
     * @param array{0: int|float|string, 1: string} $after
     */
    private static function isAfter(array $row, array $key, array $after): bool
    {
        return self::satisfies($row, ProductQuery::after($key, $after[0], $after[1]));
    }

    /**
     * @param array<string, mixed> $row
     * @param array<string, mixed> $cond
     */
    private static function satisfies(array $row, array $cond): bool
    {
        foreach ($cond as $field => $expected) {
            if ($field === '$or') {
                if (!array_filter($expected, fn ($c) => self::satisfies($row, $c))) { return false; }
                continue;
            }
            if (is_array($expected)) {
                foreach ($expected as $op => $v) {
                    $ok = match ($op) { '$gt' => $row[$field] > $v, '$lt' => $row[$field] < $v };
                    if (!$ok) { return false; }
                }
            } elseif ($row[$field] !== $expected) {
                return false;
            }
        }
        return true;
    }
}
