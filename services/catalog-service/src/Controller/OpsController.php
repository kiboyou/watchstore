<?php
/**
 * Routes techniques communes à tous les services WatchStore (port 8000, non publiées par Traefik).
 *
 * GET /healthz : {"status": "ok", "service": "catalog"} (healthcheck de l'image services/catalog-service).
 * GET /metrics : métriques Prometheus au format texte, lues dans Redis par le CollectorRegistry promphp
 *                (écrites par TelemetrySubscriber via HttpMetrics) ; collectées par Prometheus grâce
 *                au label prometheus.scrape=true de services/catalog-service/compose.yaml.
 * Aucune authentification : seul le préfixe /v1/catalog est exposé par la gateway.
 */
declare(strict_types=1);

namespace App\Controller;

use Prometheus\CollectorRegistry;
use Prometheus\RenderTextFormat;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\Routing\Attribute\Route;

/** /healthz et /metrics : mêmes conventions que les services Python. */
final class OpsController
{
    public function __construct(private readonly CollectorRegistry $registry) {}

    #[Route('/healthz', methods: ['GET'])]
    public function health(): JsonResponse
    {
        return new JsonResponse(['status' => 'ok', 'service' => 'catalog']);
    }

    #[Route('/metrics', methods: ['GET'])]
    public function metrics(): Response
    {
        // PHP ne garde rien en mémoire entre deux requêtes : les compteurs vivent dans Redis,
        // alimentés par App\EventListener\TelemetrySubscriber (registre partagé, cf. services.yaml).
        return new Response((new RenderTextFormat())->render($this->registry->getMetricFamilySamples()), 200, ['Content-Type' => RenderTextFormat::MIME_TYPE]);
    }
}
