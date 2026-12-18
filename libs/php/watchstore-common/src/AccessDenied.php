<?php
/**
 * Exception de refus d'accès partagée par les services PHP (bibliothèque watchstore/common).
 *
 * Entrées : code HTTP (401 ou 403) et motif court : missing_token, expired_token, invalid_token,
 *           invalid_claims, role_not_allowed ou scope_missing.
 * Sortie : errorCode() renvoie UNAUTHENTICATED (401) ou FORBIDDEN (403), codes du format d'erreur commun.
 * Levée uniquement par JwtVerifier ; interceptée dans le catalogue par GraphQLController, SchemaFactory
 * et AccessDeniedListener.
 */
declare(strict_types=1);

namespace WatchStore\Common;

final class AccessDenied extends \RuntimeException
{
    public function __construct(public readonly int $httpCode, public readonly string $reason)
    {
        parent::__construct($reason, $httpCode);
    }

    public function errorCode(): string
    {
        return $this->httpCode === 401 ? 'UNAUTHENTICATED' : 'FORBIDDEN';
    }
}
