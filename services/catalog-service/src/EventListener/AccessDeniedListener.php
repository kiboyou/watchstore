<?php
/**
 * Écouteur kernel.exception : convertit une WatchStore\Common\AccessDenied non interceptée en réponse
 * JSON au format d'erreur commun {code, message, trace_id}, HTTP 401 ou 403.
 *
 * Entrée : l'exception levée pendant le traitement d'une requête Symfony.
 * Sortie : JsonResponse UNAUTHENTICATED ou FORBIDDEN, avec le trace_id du span SERVER de TelemetrySubscriber.
 * Filet de sécurité : GraphQLController et SchemaFactory interceptent déjà AccessDenied eux-mêmes ; le refus
 * a été journalisé (message access_denied, category audit) par JwtVerifier avant d'arriver ici.
 */
declare(strict_types=1);

namespace App\EventListener;

use OpenTelemetry\API\Trace\Span;
use Symfony\Component\EventDispatcher\Attribute\AsEventListener;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpKernel\Event\ExceptionEvent;
use WatchStore\Common\AccessDenied;

/** Transforme AccessDenied en réponse 401/403 au format d'erreur commun. */
#[AsEventListener]
final class AccessDeniedListener
{
    public function __invoke(ExceptionEvent $event): void
    {
        $e = $event->getThrowable();
        if ($e instanceof AccessDenied) {
            $ctx = Span::getCurrent()->getContext();      // span SERVER ouvert par TelemetrySubscriber
            $event->setResponse(new JsonResponse(['code' => $e->errorCode(), 'message' => $e->reason,
                                                  'trace_id' => $ctx->isValid() ? $ctx->getTraceId() : null], $e->httpCode));
        }
    }
}
