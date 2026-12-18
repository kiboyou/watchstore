<?php
/**
 * Écriture des métriques HTTP Prometheus du service dans Redis (promphp).
 *
 * Entrées : méthode, gabarit de route, code HTTP et durée, fournis par TelemetrySubscriber en fin de requête.
 * Sorties : http_requests_total{method, handler, status} et http_request_duration_seconds{method, handler},
 *           relues par OpsController sur /metrics.
 * handlerLabel() remplace les valeurs des paramètres de route par leur nom et renvoie none hors route,
 * pour borner le nombre de séries. Testé par tests/Unit/TelemetryTest.php.
 */
declare(strict_types=1);

namespace App\Infra;

use Prometheus\CollectorRegistry;
use Symfony\Component\DependencyInjection\Attribute\AutowireServiceClosure;
use Symfony\Component\HttpFoundation\Request;

/**
 * Métriques HTTP exposées sur /metrics, mêmes noms et mêmes labels que les services Python
 * (prometheus-fastapi-instrumentator, cf. libs/python/watchstore_common/telemetry.py) :
 *   http_requests_total{method, handler, status}            (compteur)
 *   http_request_duration_seconds{method, handler}          (histogramme)
 * Le label « service » n'est PAS écrit ici : Prometheus l'ajoute à la collecte (relabel depuis le nom
 * du service Compose, observability/prometheus/prometheus.yml). L'écrire aussi le ferait renommer en
 * « exported_service ». C'est ce label qui sert à service:error_ratio:5m (observability/prometheus/rules.yml).
 *
 * PHP ne garde rien en mémoire entre deux requêtes : les valeurs vivent dans Redis (promphp).
 */
final class HttpMetrics
{
    /** Secondes. Plus fin que les seaux Python (0,1 / 0,5 / 1) pour voir les requêtes Mongo rapides. */
    private const BUCKETS = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0];

    /** @param \Closure(): CollectorRegistry $registry chargé à la demande : Redis n'est contacté qu'au moment d'écrire */
    public function __construct(#[AutowireServiceClosure(CollectorRegistry::class)] private readonly \Closure $registry) {}

    public function observe(string $method, string $handler, int $status, float $seconds): void
    {
        /** @var CollectorRegistry $registry */
        $registry = ($this->registry)();
        $registry->getOrRegisterCounter('', 'http_requests_total', 'Requêtes HTTP traitées', ['method', 'handler', 'status'])
            ->inc([$method, $handler, (string) $status]);
        $registry->getOrRegisterHistogram('', 'http_request_duration_seconds', 'Durée de traitement des requêtes HTTP',
            ['method', 'handler'], self::BUCKETS)
            ->observe($seconds, [$method, $handler]);
    }

    /**
     * Gabarit de la route (« /v1/items/{id} ») plutôt que le chemin réel, pour borner le nombre de séries.
     * Requête qui ne correspond à aucune route (404) : « none », comme côté Python.
     */
    public static function handlerLabel(Request $request): string
    {
        if (!is_string($request->attributes->get('_route'))) {
            return 'none';
        }
        $path = $request->getPathInfo();
        foreach ((array) $request->attributes->get('_route_params', []) as $name => $value) {
            if (is_string($name) && !str_starts_with($name, '_') && is_scalar($value) && (string) $value !== '') {
                $path = (string) preg_replace('#/' . preg_quote((string) $value, '#') . '(?=/|$)#', '/{' . $name . '}', $path, 1);
            }
        }
        return $path;
    }
}
