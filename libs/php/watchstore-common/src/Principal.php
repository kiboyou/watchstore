<?php
/**
 * Identité extraite d'un JWT vérifié : sub, rôles et scopes (bibliothèque watchstore/common).
 *
 * Entrée : les claims décodés par JwtVerifier::verify().
 * Sorties : hasAnyRole() (au moins un rôle commun avec la liste autorisée) et hasScope().
 * Dans le catalogue, il est rangé dans le contexte GraphQL (clé principal) et relu par SchemaFactory
 * pour chaque champ protégé.
 */
declare(strict_types=1);

namespace WatchStore\Common;

/** Identité extraite d'un JWT vérifié (claims sub, roles, scopes). */
final class Principal
{
    /** @param list<string> $roles @param list<string> $scopes */
    public function __construct(public readonly string $sub, public readonly array $roles, public readonly array $scopes = []) {}

    /** @param list<string> $allowed */
    public function hasAnyRole(array $allowed): bool
    {
        return array_intersect($this->roles, $allowed) !== [];
    }

    public function hasScope(string $scope): bool
    {
        return in_array($scope, $this->scopes, true);
    }
}
