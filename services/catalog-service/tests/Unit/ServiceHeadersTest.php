<?php
/**
 * Tests unitaires de Resolvers::serviceHeaders : le jeton du compte technique svc-catalog n'est demandé
 * qu'au moment d'appeler Stock ou Commandes, et son échec devient une erreur GraphQL avec code.
 *
 * Cas couverts : en-tête Authorization construit par la fonction du contexte ; Auth injoignable (exception)
 * → ClientError DEPENDENCY_UNAVAILABLE (et non « Internal server error »).
 * Lancement : vendor/bin/phpunit tests depuis services/catalog-service. Aucun service requis.
 */
declare(strict_types=1);

namespace App\Tests\Unit;

use App\Catalog\Resolvers;
use App\GraphQL\ClientError;
use PHPUnit\Framework\TestCase;

final class ServiceHeadersTest extends TestCase
{
    public function testEnTeteFourniParLeContexte(): void
    {
        $ctx = ['service_headers' => fn () => ['Authorization' => 'Bearer abc']];
        self::assertSame(['Authorization' => 'Bearer abc'], Resolvers::serviceHeaders($ctx));
    }

    public function testAuthInjoignableDonneDependencyUnavailable(): void
    {
        $ctx = ['service_headers' => fn () => throw new \RuntimeException('Connection refused')];
        try {
            Resolvers::serviceHeaders($ctx);
            self::fail('ClientError attendue');
        } catch (ClientError $e) {
            self::assertSame(['code' => 'DEPENDENCY_UNAVAILABLE'], $e->getExtensions());
        }
    }
}
