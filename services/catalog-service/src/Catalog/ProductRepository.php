<?php
/**
 * Accès MongoDB à la base catalog : collections products (fiches montres) et counters (identifiants).
 *
 * Entrées : MongoDB\Client (MONGO_URI, utilisateur svc_catalog, replica set rs0) et les critères venant
 *           de Resolvers (filtres, tri, curseur, champs modifiés, promotion).
 * Sorties : documents sous forme de tableaux PHP (typeMap array), booléen de succès ou nombre de produits.
 * Règles : product_id WS-000123 attribué par un compteur atomique (counters, _id product_id) ; pagination
 *          keyset (pipeline d'agrégation, critères de ProductQuery) et comptage du filtre pour totalCount ; verrou
 *          optimiste sur le champ version ; chaque écriture incrémente version et met à jour updated_at ;
 *          archiver = status inactive + archived_at ; Black Friday = un seul updateMany sur les produits actifs.
 * Aucun code Kafka : Debezium lit le change stream de catalog.products vers watchstore.catalog.v1 (ADR-018).
 */
declare(strict_types=1);

namespace App\Catalog;

use MongoDB\BSON\UTCDateTime;
use MongoDB\Client;
use MongoDB\Collection;
use MongoDB\Operation\FindOneAndUpdate;

/** Accès à catalog.products. Aucun code Kafka ici : Debezium lit le change stream (ADR-018). */
final class ProductRepository
{
    private Collection $products;
    private Collection $counters;

    public function __construct(Client $client)
    {
        $db = $client->selectDatabase('catalog', ['typeMap' => ['root' => 'array', 'document' => 'array', 'array' => 'array']]);
        $this->products = $db->selectCollection('products');
        $this->counters = $db->selectCollection('counters');
    }

    /** product_id attribué par l'application, compteur atomique : WS-000123 */
    public function nextProductId(): string
    {
        $c = $this->counters->findOneAndUpdate(['_id' => 'product_id'], ['$inc' => ['seq' => 1]],
            ['upsert' => true, 'returnDocument' => FindOneAndUpdate::RETURN_DOCUMENT_AFTER]);
        return sprintf('WS-%06d', $c['seq']);
    }

    /** @return array<string, mixed>|null */
    public function find(string $productId): ?array
    {
        return $this->products->findOne(['product_id' => $productId]);
    }

    /**
     * @param list<string> $ids
     * @return list<array<string, mixed>>
     */
    public function findMany(array $ids): array
    {
        return $this->products->find(['product_id' => ['$in' => $ids]])->toArray();
    }

    /**
     * Une page de products : filtre, puis (si curseur) « après le dernier élément lu » dans l'ordre du tri.
     * Lit $limit + 1 documents pour que l'appelant sache s'il existe une page suivante.
     *
     * @param array<string, mixed> $q filtre construit par ProductQuery::filter
     * @param array{field: string, dir: int} $key clé de tri (ProductQuery::sortKey)
     * @param array{0: int|float|string, 1: string}|null $after curseur décodé (valeur du champ, product_id)
     * @return list<array<string, mixed>>
     */
    public function search(array $q, array $key, int $limit, ?array $after): array
    {
        $pipeline = [['$match' => (object) $q]];        // $text doit être dans le premier $match
        if ($key['field'] === ProductQuery::SCORE) {
            $pipeline[] = ['$addFields' => [ProductQuery::SCORE => ['$meta' => 'textScore']]];
        }
        if ($after !== null) {
            $pipeline[] = ['$match' => ProductQuery::after($key, $after[0], $after[1])];
        }
        $pipeline[] = ['$sort' => ProductQuery::mongoSort($key)];
        $pipeline[] = ['$limit' => $limit + 1];
        return $this->products->aggregate($pipeline)->toArray();
    }

    /** @param array<string, mixed> $q filtre construit par ProductQuery::filter (totalCount de products) */
    public function count(array $q): int
    {
        return $this->products->countDocuments($q);
    }

    /** @param array<string, mixed> $doc */
    public function insert(array $doc): void
    {
        $now = new UTCDateTime();
        $this->products->insertOne($doc + ['created_at' => $now, 'updated_at' => $now, 'version' => 1, 'promotion' => null]);
    }

    /**
     * Verrou optimiste : la mise à jour échoue si la version a changé entre la lecture et l'écriture.
     *
     * @param array<string, mixed> $set
     */
    public function update(string $productId, int $expectedVersion, array $set): bool
    {
        $r = $this->products->updateOne(['product_id' => $productId, 'version' => $expectedVersion],
            ['$set' => $set + ['updated_at' => new UTCDateTime()], '$inc' => ['version' => 1]]);
        return $r->getModifiedCount() === 1;
    }

    public function setStatus(string $productId, string $status): void
    {
        $this->products->updateOne(['product_id' => $productId], ['$set' => [
            'status' => $status, 'archived_at' => $status === 'inactive' ? new UTCDateTime() : null, 'updated_at' => new UTCDateTime()],
            '$inc' => ['version' => 1]]);
    }

    /** @return list<string> marques distinctes des produits actifs (le tri est fait par l'appelant) */
    public function activeBrands(): array
    {
        return array_values(array_filter($this->products->distinct('brand', ['status' => 'active']),
            fn ($b) => is_string($b) && $b !== ''));
    }

    /**
     * Pose la même promotion sur tous les produits actifs qui répondent aux critères (Black Friday).
     * Une seule requête updateMany : chaque document reçoit la promotion, une nouvelle date de mise
     * à jour et une version incrémentée (un updateProduct concurrent sur l'ancienne version échoue).
     * @param array{category?: string, product_ids?: list<string>, launched_before?: UTCDateTime} $criteria
     * @param array{code: string, percent: int, starts_at: UTCDateTime, ends_at: UTCDateTime} $promotion
     * @return int nombre de produits concernés
     */
    public function applyPromotion(array $criteria, array $promotion): int
    {
        $q = ['status' => 'active'];
        if (isset($criteria['category'])) { $q['category'] = $criteria['category']; }
        if (isset($criteria['product_ids'])) { $q['product_id'] = ['$in' => $criteria['product_ids']]; }
        if (isset($criteria['launched_before'])) { $q['launch_date'] = ['$lt' => $criteria['launched_before']]; }
        $r = $this->products->updateMany($q, ['$set' => ['promotion' => $promotion, 'updated_at' => new UTCDateTime()],
                                              '$inc' => ['version' => 1]]);
        return (int) $r->getMatchedCount();
    }

    public function delete(string $productId): void
    {
        $this->products->deleteOne(['product_id' => $productId]);
    }
}
