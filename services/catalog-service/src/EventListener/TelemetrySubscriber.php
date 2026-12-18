<?php
/**
 * Instrumentation HTTP du service : un span OpenTelemetry SERVER et deux métriques Prometheus par requête.
 *
 * Entrées : événements du noyau Symfony (request, exception, response, terminate) et en-tête traceparent entrant.
 * Sorties : span exporté vers le collecteur OTLP (TracerProvider de App\Infra\Tracing) ; compteur
 *           http_requests_total et histogramme http_request_duration_seconds écrits dans Redis (HttpMetrics).
 * Un échec d'export ou de Redis est journalisé (trace_export_failed, metrics_write_failed) sans faire
 * échouer la requête. /healthz et /metrics sont exclus. Détail des étapes dans le docblock de la classe.
 */
declare(strict_types=1);

namespace App\EventListener;

use App\Infra\HttpMetrics;
use OpenTelemetry\API\Instrumentation\Configurator;
use OpenTelemetry\API\Trace\Propagation\TraceContextPropagator;
use OpenTelemetry\API\Trace\SpanInterface;
use OpenTelemetry\API\Trace\SpanKind;
use OpenTelemetry\API\Trace\StatusCode;
use OpenTelemetry\Context\ScopeInterface;
use OpenTelemetry\SDK\Trace\TracerProviderInterface;
use Psr\Log\LoggerInterface;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpKernel\Event\ExceptionEvent;
use Symfony\Component\HttpKernel\Event\RequestEvent;
use Symfony\Component\HttpKernel\Event\ResponseEvent;
use Symfony\Component\HttpKernel\Event\TerminateEvent;
use Symfony\Component\HttpKernel\HttpKernelInterface;
use Symfony\Component\HttpKernel\KernelEvents;

/**
 * Trace et métriques de chaque requête HTTP (équivalent PHP de FastAPIInstrumentor + Instrumentator) :
 *  - kernel.request   : reprise du traceparent entrant (W3C), span SERVER rendu actif (trace_id dans les logs,
 *                       propagation vers Stock et Commandes par ResilientClient) ;
 *  - kernel.exception : exception attachée au span ;
 *  - kernel.response  : durée et code HTTP figés, span terminé (avant l'envoi de la réponse) ;
 *  - kernel.terminate : après l'envoi, export des spans et écriture des métriques dans Redis
 *                       (hors du temps de réponse vu par le client).
 * /healthz et /metrics ne sont ni tracés ni comptés, comme côté Python.
 */
final class TelemetrySubscriber implements EventSubscriberInterface
{
    private const UNTRACKED = ['/healthz', '/metrics'];

    private ?SpanInterface $span = null;
    private ?ScopeInterface $spanScope = null;
    private ?ScopeInterface $globalsScope = null;
    private int $startedAt = 0;
    /** @var array{method: string, handler: string, status: int, seconds: float}|null */
    private ?array $observation = null;

    public function __construct(private readonly TracerProviderInterface $tracerProvider, private readonly HttpMetrics $metrics,
                                private readonly LoggerInterface $logger) {}

    public static function getSubscribedEvents(): array
    {
        return [
            // Avant le routeur (32) et la sécurité : le span couvre tout le traitement.
            KernelEvents::REQUEST => ['onRequest', 4096],
            KernelEvents::EXCEPTION => ['onException', 4096],
            // Après les autres écouteurs de réponse : le code HTTP est définitif.
            KernelEvents::RESPONSE => ['onResponse', -4096],
            KernelEvents::TERMINATE => ['onTerminate', -4096],
        ];
    }

    public function onRequest(RequestEvent $event): void
    {
        $request = $event->getRequest();
        if (!$event->isMainRequest() || !self::isTracked($request)) {
            return;
        }
        $this->startedAt = hrtime(true);
        $this->observation = null;
        // Rend le TracerProvider du SDK visible par Globals::tracerProvider() (spans CLIENT de ResilientClient).
        $this->globalsScope = Configurator::create()
            ->withTracerProvider($this->tracerProvider)
            ->withPropagator(TraceContextPropagator::getInstance())
            ->activate();
        // traceparent / tracestate entrants (gateway, front, autre service) : la trace continue ici.
        $parent = TraceContextPropagator::getInstance()->extract($request->headers->all());
        $method = $request->getMethod();
        $this->span = $this->tracerProvider->getTracer('watchstore.catalog')
            ->spanBuilder($method)          // nom définitif « POST /v1/catalog/graphql » fixé dans onResponse
            ->setParent($parent)
            ->setSpanKind(SpanKind::KIND_SERVER)
            ->setAttribute('http.request.method', $method)
            ->setAttribute('url.path', $request->getPathInfo())
            ->setAttribute('url.scheme', $request->getScheme())
            ->setAttribute('user_agent.original', (string) $request->headers->get('User-Agent', ''))
            ->startSpan();
        $this->spanScope = $this->span->storeInContext($parent)->activate();
    }

    public function onException(ExceptionEvent $event): void
    {
        if ($event->isMainRequest()) {
            $this->span?->recordException($event->getThrowable());
        }
    }

    public function onResponse(ResponseEvent $event): void
    {
        if (!$event->isMainRequest() || $this->span === null || $this->observation !== null) {
            return;
        }
        $request = $event->getRequest();
        $status = $event->getResponse()->getStatusCode();
        $handler = HttpMetrics::handlerLabel($request);
        $this->observation = ['method' => $request->getMethod(), 'handler' => $handler, 'status' => $status,
                              'seconds' => (hrtime(true) - $this->startedAt) / 1e9];
        $this->span->updateName($request->getMethod() . ' ' . $handler)
            ->setAttribute('http.route', $handler)
            ->setAttribute('http.response.status_code', $status);
        if ($status >= 500) {
            $this->span->setStatus(StatusCode::STATUS_ERROR);
        }
        $this->span->end();
    }

    public function onTerminate(TerminateEvent $event): void
    {
        if ($this->span === null) {
            return;
        }
        if ($this->observation === null) {          // réponse jamais passée par kernel.response (cas limite)
            $this->onResponse(new ResponseEvent($event->getKernel(), $event->getRequest(), HttpKernelInterface::MAIN_REQUEST, $event->getResponse()));
        }
        $observation = $this->observation;
        $this->spanScope?->detach();
        $this->globalsScope?->detach();
        $this->span = $this->spanScope = $this->globalsScope = $this->observation = null;

        // Ni l'export des traces ni Redis ne doivent faire échouer une requête déjà servie.
        try {
            $this->tracerProvider->forceFlush();
        } catch (\Throwable $e) {
            $this->logger->warning('trace_export_failed', ['category' => 'app', 'error' => $e->getMessage()]);
        }
        if ($observation === null) {
            return;
        }
        try {
            $this->metrics->observe($observation['method'], $observation['handler'], $observation['status'], $observation['seconds']);
        } catch (\Throwable $e) {
            $this->logger->warning('metrics_write_failed', ['category' => 'app', 'error' => $e->getMessage()]);
        }
    }

    /** /healthz et /metrics sont exclus (sondes et collecte Prometheus toutes les 5 s). */
    public static function isTracked(Request $request): bool
    {
        return !in_array($request->getPathInfo(), self::UNTRACKED, true);
    }
}
