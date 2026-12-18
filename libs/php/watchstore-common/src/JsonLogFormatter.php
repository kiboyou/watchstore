<?php
/**
 * Formateur Monolog : une ligne JSON par log au format commun contracts/logs/log_record.schema.json.
 *
 * Entrées : un LogRecord Monolog et le nom du service (argument du constructeur, catalog dans services.yaml).
 * Sortie : {ts, level, service, language php, category, msg, trace_id} complété par le contexte du log,
 *          écrit sur la sortie standard par le handler stdout (config/packages/monolog.yaml du service).
 * category vaut app par défaut (audit pour les refus d'accès de JwtVerifier) ; trace_id vient du span
 * OpenTelemetry courant. Fluent Bit envoie ensuite tout dans Loki, et les lignes audit dans Kafka.
 */
declare(strict_types=1);

namespace WatchStore\Common;

use Monolog\Formatter\JsonFormatter;
use Monolog\LogRecord;
use OpenTelemetry\API\Trace\Span;

/** Logs JSON au format commun contracts/logs/log_record.schema.json (même format que Python). */
final class JsonLogFormatter extends JsonFormatter
{
    public function __construct(private readonly string $service)
    {
        parent::__construct(self::BATCH_MODE_NEWLINES, true);
    }

    public function format(LogRecord $record): string
    {
        $ctx = Span::getCurrent()->getContext();
        return $this->toJson([
            'ts' => $record->datetime->format(\DATE_ATOM),
            'level' => strtolower($record->level->getName()),
            'service' => $this->service,
            'language' => 'php',
            'category' => $record->context['category'] ?? 'app',
            'msg' => $record->message,
            'trace_id' => $ctx->isValid() ? $ctx->getTraceId() : null,
        ] + $record->context, true) . "\n";
    }
}
