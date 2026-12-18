<?php
/**
 * Filtre, tri et pagination par curseur de la requête GraphQL products (fonctions pures, sans MongoDB).
 *
 * Entrées : ProductFilter et ProductSort du contrat contracts/graphql/catalog.v1.graphql, curseur after.
 * Sorties : filtre MongoDB, ordre de tri, condition « après le curseur » (keyset) et curseurs opaques.
 * Règles : chaque tri a une clé (champ, sens) complétée par product_id croissant pour départager les
 *   égalités ; NEWEST = product_id décroissant (identifiant attribué par un compteur, donc ordre de
 *   création) ; RELEVANCE = score de l'index texte décroissant si search est fourni, sinon NEWEST ;
 *   le curseur encode (tri, valeur du champ, product_id) en base64 JSON et n'est valable que pour le tri
 *   qui l'a produit (sinon VALIDATION_FAILED, levé par Resolvers).
 * Utilisé par Resolvers::connection et ProductRepository::search ; testé par tests/Unit/ProductQueryTest.php.
 */
declare(strict_types=1);

namespace App\Catalog;

/** Pagination keyset de products : la page suivante reprend exactement après le dernier élément lu. */
final class ProductQuery
{
    public const DEFAULT_FIRST = 20;
    public const MAX_FIRST = 100;
    /** Champ calculé (score $text) ajouté aux documents par ProductRepository::search pour le tri RELEVANCE. */
    public const SCORE = '_score';

    /**
     * Clé de tri d'un ProductSort du contrat.
     *
     * @return array{field: string, dir: int}
     */
    public static function sortKey(string $sort, bool $hasSearch): array
    {
        return match ($sort) {
            'PRICE_ASC' => ['field' => 'price_cents', 'dir' => 1],
            'PRICE_DESC' => ['field' => 'price_cents', 'dir' => -1],
            'NAME_ASC' => ['field' => 'name', 'dir' => 1],
            'RELEVANCE' => $hasSearch ? ['field' => self::SCORE, 'dir' => -1] : ['field' => 'product_id', 'dir' => -1],
            default => ['field' => 'product_id', 'dir' => -1],   // NEWEST : les plus récents d'abord
        };
    }

    /**
     * Ordre MongoDB : le champ de tri puis product_id croissant (ordre total, indispensable au keyset).
     *
     * @param array{field: string, dir: int} $key
     * @return array<string, int>
     */
    public static function mongoSort(array $key): array
    {
        return $key['field'] === 'product_id' ? ['product_id' => $key['dir']] : [$key['field'] => $key['dir'], 'product_id' => 1];
    }

    /**
     * Filtre MongoDB d'un ProductFilter (sans la condition de curseur : sert aussi à totalCount).
     *
     * @param array<string, mixed> $filter
     * @return array<string, mixed>
     */
    public static function filter(array $filter): array
    {
        $q = [];
        if (isset($filter['category'])) { $q['category'] = strtolower($filter['category']); }
        if (isset($filter['brand'])) { $q['brand'] = $filter['brand']; }
        if (isset($filter['status'])) { $q['status'] = strtolower($filter['status']); }
        if (isset($filter['minPriceCents']) || isset($filter['maxPriceCents'])) {
            $q['price_cents'] = array_filter(['$gte' => $filter['minPriceCents'] ?? null, '$lte' => $filter['maxPriceCents'] ?? null], fn ($v) => $v !== null);
        }
        if (!empty($filter['search'])) { $q['$text'] = ['$search' => $filter['search'], '$language' => 'french']; }
        return $q;
    }

    /**
     * Condition « strictement après (value, productId) » dans l'ordre de mongoSort().
     *
     * @param array{field: string, dir: int} $key
     * @return array<string, mixed>
     */
    public static function after(array $key, int|float|string $value, string $productId): array
    {
        if ($key['field'] === 'product_id') {
            return ['product_id' => [$key['dir'] === 1 ? '$gt' : '$lt' => $productId]];
        }
        $op = $key['dir'] === 1 ? '$gt' : '$lt';
        return ['$or' => [
            [$key['field'] => [$op => $value]],
            [$key['field'] => $value, 'product_id' => ['$gt' => $productId]],
        ]];
    }

    /**
     * @param array{field: string, dir: int} $key
     * @param array<string, mixed> $row document produit (avec SCORE pour RELEVANCE)
     */
    public static function encodeCursor(array $key, array $row): string
    {
        return base64_encode((string) json_encode([$key['field'], $row[$key['field']] ?? null, $row['product_id']]));
    }

    /**
     * @param array{field: string, dir: int} $key
     * @return array{0: int|float|string, 1: string} valeur du champ de tri et product_id
     * @throws \InvalidArgumentException curseur illisible ou produit par un autre tri
     */
    public static function decodeCursor(string $cursor, array $key): array
    {
        $raw = base64_decode($cursor, true);
        $data = $raw === false ? null : json_decode($raw, true);
        if (!is_array($data) || count($data) !== 3 || !array_is_list($data) || !is_string($data[2])
            || !(is_int($data[1]) || is_float($data[1]) || is_string($data[1]))) {
            throw new \InvalidArgumentException('Curseur invalide');
        }
        if ($data[0] !== $key['field']) {
            throw new \InvalidArgumentException('Curseur produit par un autre tri');
        }
        return [$data[1], $data[2]];
    }
}
