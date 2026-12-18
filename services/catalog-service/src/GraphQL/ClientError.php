<?php
/**
 * Erreur GraphQL destinée au client : message lisible et code stable dans extensions.code.
 *
 * Entrées : un message en français et des extensions ; codes utilisés : NOT_FOUND, VALIDATION_FAILED,
 *           VERSION_CONFLICT, PRODUCT_HAS_ORDERS (Resolvers) et FORBIDDEN (SchemaFactory).
 * Sortie : une entrée de errors[] dans la réponse GraphQL, {message, extensions: {code}}.
 * Les autres exceptions ne sont pas montrées au client : graphql-php les remplace par
 * « Internal server error » (DebugFlag::NONE dans GraphQLController).
 */
declare(strict_types=1);

namespace App\GraphQL;

use GraphQL\Error\ProvidesExtensions;
use GraphQL\Error\UserError;

/**
 * Erreur métier montrée au client avec un code stable (extensions.code).
 * UserError seul n'accepte pas d'extensions : graphql-php les lit via ProvidesExtensions.
 */
final class ClientError extends UserError implements ProvidesExtensions
{
    /** @param array<string, mixed> $extensions */
    public function __construct(string $message, private readonly array $extensions = [])
    {
        parent::__construct($message);
    }

    /** @return array<string, mixed> */
    public function getExtensions(): array
    {
        return $this->extensions;
    }
}
