<?php
/**
 * Client HTTP résilient des appels entre services PHP (ADR-012), pendant de resilience.py côté Python.
 *
 * Entrées : nom de la cible (inventory, orders), URL de base (INVENTORY_URL, ORDERS_URL), connexion Redis,
 *           réglages (timeout 2 s, 2 nouvelles tentatives, 5 appels minimum, demi-ouverture après 15 s).
 * Sorties : la réponse Symfony HttpClient, ou une RuntimeException de code 503 si le circuit est ouvert
 *           ou si la cible ne répond pas.
 * Mécanismes : retry de RetryableHttpClient ; disjoncteur Ganesha (50 % d'échecs sur 30 s) dont l'état
 * est dans Redis ; un 5xx ou une absence de réponse compte comme échec, un 4xx non ; span CLIENT et
 * en-tête traceparent propagé vers le service appelé.
 */
declare(strict_types=1);

namespace WatchStore\Common;

use Ackintosh\Ganesha;
use Ackintosh\Ganesha\Builder;
use Ackintosh\Ganesha\Storage\Adapter\Redis as RedisAdapter;
use OpenTelemetry\API\Globals;
use OpenTelemetry\API\Trace\Propagation\TraceContextPropagator;
use OpenTelemetry\API\Trace\SpanKind;
use OpenTelemetry\API\Trace\StatusCode;
use Symfony\Component\HttpClient\HttpClient;
use Symfony\Component\HttpClient\RetryableHttpClient;
use Symfony\Contracts\HttpClient\HttpClientInterface;
use Symfony\Contracts\HttpClient\ResponseInterface;

/**
 * Client HTTP résilient côté PHP (ADR-012) :
 * timeout et retry fournis par Symfony HttpClient, circuit breaker Ganesha.
 * PHP ne partage pas la mémoire entre requêtes : l'état du breaker est stocké dans Redis.
 * Traces : chaque appel est un span CLIENT et part avec l'en-tête traceparent (W3C), ce qui relie
 * dans Jaeger la requête du service appelant à celle du service appelé. Sans SDK OpenTelemetry
 * enregistré, le span est inerte mais le traceparent du span courant est quand même transmis.
 */
final class ResilientClient
{
    private HttpClientInterface $http;
    private Ganesha $breaker;

    public function __construct(private readonly string $target, string $baseUrl, \Redis $redis,
                                float $timeoutS = 2.0, int $maxRetries = 2, int $failureThreshold = 5, int $resetTimeoutS = 15)
    {
        $this->http = new RetryableHttpClient(HttpClient::createForBaseUri($baseUrl, ['timeout' => $timeoutS, 'max_duration' => $timeoutS * 2]), null, $maxRetries);
        // Stratégie « rate » : l'adaptateur Redis de Ganesha ne gère pas la stratégie « count ».
        // Ouvert si au moins 50 % d'échecs sur 30 s, dès $failureThreshold appels dans la fenêtre.
        $this->breaker = Builder::withRateStrategy()
            ->adapter(new RedisAdapter($redis))
            ->timeWindow(30)
            ->failureRateThreshold(50)
            ->minimumRequests($failureThreshold)
            ->intervalToHalfOpen($resetTimeoutS)
            ->build();
    }

    /** @param array<string, mixed> $options */
    public function request(string $method, string $url, array $options = []): ResponseInterface
    {
        $span = Globals::tracerProvider()->getTracer('watchstore.common.resilient_client')
            ->spanBuilder("$method {$this->target}")
            ->setSpanKind(SpanKind::KIND_CLIENT)
            ->setAttribute('http.request.method', $method)
            ->setAttribute('url.path', $url)
            ->setAttribute('peer.service', $this->target)
            ->startSpan();
        $scope = $span->activate();
        try {
            if (!$this->breaker->isAvailable($this->target)) {
                $span->setStatus(StatusCode::STATUS_ERROR, 'circuit ouvert');
                throw new \RuntimeException("{$this->target} indisponible (circuit ouvert)", 503);
            }
            $carrier = [];
            TraceContextPropagator::getInstance()->inject($carrier);     // traceparent du span CLIENT
            $options['headers'] = ($options['headers'] ?? []) + $carrier;
            try {
                $response = $this->http->request($method, $url, $options);
                $status = $response->getStatusCode();          // force la requête
            } catch (\Throwable $e) {
                $this->breaker->failure($this->target);
                $span->recordException($e)->setStatus(StatusCode::STATUS_ERROR, 'pas de réponse');
                throw new \RuntimeException("{$this->target} ne répond pas", 503, $e);
            }
            $span->setAttribute('http.response.status_code', $status);
            if ($status >= 500) {
                $this->breaker->failure($this->target);
                $span->setStatus(StatusCode::STATUS_ERROR);
            } else {
                $this->breaker->success($this->target);
            }
            return $response;
        } finally {
            $scope->detach();
            $span->end();
        }
    }
}
