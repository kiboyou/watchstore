<?php
/**
 * Tests unitaires de la télémétrie et du prix courant, sans Redis, MongoDB ni collecteur.
 *
 * - Tracing::tracesEndpoint : otel-collector:4317 devient http://otel-collector:4318/v1/traces, un autre
 *   port est conservé, la surcharge est prioritaire, pas d'adresse donne null ;
 * - HttpMetrics::handlerLabel : gabarit de route avec {id}, none hors route ;
 * - Resolvers::currentPrice : remise de 30 % appliquée pendant la période, pas avant.
 * Lancement : vendor/bin/phpunit tests depuis services/catalog-service (extension mongodb requise pour UTCDateTime).
 */
declare(strict_types=1);

namespace App\Tests\Unit;

use App\Catalog\Resolvers;
use App\Infra\HttpMetrics;
use App\Infra\Tracing;
use MongoDB\BSON\UTCDateTime;
use PHPUnit\Framework\TestCase;
use Symfony\Component\HttpFoundation\Request;

final class TelemetryTest extends TestCase
{
    public function testEndpointGrpcConvertiEnHttp(): void
    {
        self::assertSame('http://otel-collector:4318/v1/traces', Tracing::tracesEndpoint('otel-collector:4317'));
        self::assertSame('http://collector:9999/v1/traces', Tracing::tracesEndpoint('http://collector:9999/'));
        self::assertSame('http://x:4318/v1/traces', Tracing::tracesEndpoint('', 'http://x:4318/v1/traces'));
        self::assertNull(Tracing::tracesEndpoint(''));
    }

    public function testLabelHandlerUtiliseLeGabaritDeRoute(): void
    {
        $r = Request::create('/v1/catalog/items/WS-000123/images');
        $r->attributes->set('_route', 'item_images');
        $r->attributes->set('_route_params', ['id' => 'WS-000123']);
        self::assertSame('/v1/catalog/items/{id}/images', HttpMetrics::handlerLabel($r));

        $unmatched = Request::create('/inexistant/42');
        self::assertSame('none', HttpMetrics::handlerLabel($unmatched));
    }

    public function testPromotionAppliqueeSeulementPendantSaPeriode(): void
    {
        $now = time() * 1000;
        $p = ['price_cents' => 100000, 'promotion' => ['code' => 'BLACK_FRIDAY', 'percent' => 30,
              'starts_at' => new UTCDateTime($now - 3_600_000), 'ends_at' => new UTCDateTime($now + 3_600_000)]];
        self::assertSame(70000, Resolvers::currentPrice($p));

        $p['promotion']['starts_at'] = new UTCDateTime($now + 3_600_000);
        $p['promotion']['ends_at'] = new UTCDateTime($now + 7_200_000);
        self::assertSame(100000, Resolvers::currentPrice($p));
    }
}
