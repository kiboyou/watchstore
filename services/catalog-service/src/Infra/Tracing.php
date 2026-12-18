<?php
/**
 * Fabrique du TracerProvider OpenTelemetry du service (factory déclarée dans config/services.yaml).
 *
 * Entrées : SERVICE_NAME, OTLP_ENDPOINT (otel-collector:4317), OTEL_EXPORTER_OTLP_TRACES_ENDPOINT,
 *           OTEL_EXPORTER_OTLP_PROTOCOL, OTEL_SDK_DISABLED.
 * Sortie : un TracerProvider ; avec une destination, les spans partent par lots (BatchSpanProcessor) en
 *          OTLP/HTTP vers http://otel-collector:4318/v1/traces, puis Jaeger (profil obs).
 * tracesEndpoint() convertit l'adresse gRPC en adresse HTTP ; testé par tests/Unit/TelemetryTest.php.
 */
declare(strict_types=1);

namespace App\Infra;

use Nyholm\Psr7\Factory\Psr17Factory;
use OpenTelemetry\Contrib\Otlp\ContentTypes;
use OpenTelemetry\Contrib\Otlp\SpanExporter;
use OpenTelemetry\SDK\Common\Attribute\Attributes;
use OpenTelemetry\SDK\Common\Export\Http\PsrTransportFactory;
use OpenTelemetry\SDK\Resource\ResourceInfo;
use OpenTelemetry\SDK\Resource\ResourceInfoFactory;
use OpenTelemetry\SDK\Trace\SpanProcessor\BatchSpanProcessor;
use OpenTelemetry\SDK\Trace\TracerProvider;
use OpenTelemetry\SDK\Trace\TracerProviderInterface;
use Symfony\Component\HttpClient\HttpClient;
use Symfony\Component\HttpClient\Psr18Client;

/**
 * SDK OpenTelemetry du service : traces exportées en OTLP/HTTP vers le collecteur (puis Jaeger).
 *
 * Les services Python parlent OTLP/gRPC sur OTLP_ENDPOINT (otel-collector:4317). En PHP, gRPC demande
 * l'extension grpc : on garde la même variable et on vise le récepteur HTTP du collecteur (port 4318,
 * chemin /v1/traces, déjà ouvert dans observability/otel/collector.yml). Aucune extension n'est requise :
 * google/protobuf fonctionne en PHP pur (l'extension protobuf ne ferait qu'accélérer).
 *
 * Surcharges possibles (variables standard OpenTelemetry, facultatives) :
 *   OTEL_EXPORTER_OTLP_TRACES_ENDPOINT  URL complète (ex. http://otel-collector:4318/v1/traces)
 *   OTEL_EXPORTER_OTLP_PROTOCOL          http/protobuf (défaut) ou http/json
 *   OTEL_SDK_DISABLED=true               aucune trace exportée
 */
final class Tracing
{
    public static function createTracerProvider(string $service, string $otlpEndpoint, string $tracesEndpoint = '',
                                                string $protocol = 'http/protobuf', string $sdkDisabled = 'false'): TracerProviderInterface
    {
        $resource = ResourceInfoFactory::emptyResource()->merge(ResourceInfo::create(Attributes::create([
            'service.name' => $service, 'service.namespace' => 'watchstore', 'telemetry.sdk.language' => 'php',
        ])));
        $builder = TracerProvider::builder()->setResource($resource);
        $endpoint = self::tracesEndpoint($otlpEndpoint, $tracesEndpoint);
        // Sans destination, le SDK génère quand même des identifiants : trace_id reste présent dans les logs.
        if ($endpoint !== null && strtolower($sdkDisabled) !== 'true') {
            $psr17 = new Psr17Factory();
            // Délai court : l'export a lieu après l'envoi de la réponse, mais occupe le thread PHP.
            $client = new Psr18Client(HttpClient::create(['timeout' => 2, 'max_duration' => 2]), $psr17, $psr17);
            $transport = (new PsrTransportFactory($client, $psr17, $psr17))->create(
                $endpoint,
                strtolower($protocol) === 'http/json' ? ContentTypes::JSON : ContentTypes::PROTOBUF,
                [], null, 2.0, 100, 1,
            );
            $builder->addSpanProcessor(BatchSpanProcessor::builder(new SpanExporter($transport))->build());
        }
        return $builder->build();
    }

    /**
     * « otel-collector:4317 » → « http://otel-collector:4318/v1/traces ».
     * Le port gRPC 4317 est remplacé par le port HTTP 4318 ; un autre port est conservé.
     */
    public static function tracesEndpoint(string $otlpEndpoint, string $override = ''): ?string
    {
        if (trim($override) !== '') {
            return trim($override);
        }
        $otlpEndpoint = trim($otlpEndpoint);
        if ($otlpEndpoint === '') {
            return null;
        }
        $parts = parse_url(str_contains($otlpEndpoint, '://') ? $otlpEndpoint : 'http://' . $otlpEndpoint);
        if ($parts === false || !isset($parts['host'])) {
            return null;
        }
        $scheme = in_array($parts['scheme'] ?? 'http', ['http', 'https'], true) ? $parts['scheme'] ?? 'http' : 'http';
        $port = (int) ($parts['port'] ?? 4318);
        $port = $port === 4317 ? 4318 : $port;
        $path = rtrim($parts['path'] ?? '', '/');
        if (!str_ends_with($path, '/v1/traces')) {
            $path .= '/v1/traces';
        }
        return sprintf('%s://%s:%d%s', $scheme, $parts['host'], $port, $path);
    }
}
