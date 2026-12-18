<?php
/**
 * Construit le schéma GraphQL exécutable à partir du fichier SDL du contrat (contract-first, ADR-016).
 *
 * Entrées : contracts/graphql/catalog.v1.graphql (CONTRACT_SDL_PATH, copié sous /contracts dans l'image),
 *           la table de résolveurs Resolvers::map() et JwtVerifier.
 * Sortie : un GraphQL\Type\Schema, reconstruit à chaque requête par GraphQLController.
 * Règles : l'union ProductAttributes est résolue selon la catégorie ; les types d'attributs lisent les clés
 *          snake_case ; chaque champ qui porte la directive auth du contrat vérifie les rôles du jeton
 *          et lève ClientError FORBIDDEN en cas de refus (refus journalisé en category audit).
 */
declare(strict_types=1);

namespace App\GraphQL;

use App\Catalog\Resolvers;
use GraphQL\Language\AST\DirectiveNode;
use GraphQL\Language\AST\EnumValueNode;
use GraphQL\Language\AST\ListValueNode;
use GraphQL\Type\Definition\ObjectType;
use GraphQL\Type\Schema;
use GraphQL\Utils\BuildSchema;
use WatchStore\Common\AccessDenied;
use WatchStore\Common\JwtVerifier;

/**
 * Contract-first au sens strict (ADR-016) : le serveur est construit À PARTIR du fichier SDL
 * contracts/graphql/catalog.v1.graphql, copié dans l'image. Aucun type n'est déclaré en PHP.
 * La directive @auth(roles: [...]) du contrat est appliquée à CHAQUE champ, pas seulement à l'entrée.
 */
final class SchemaFactory
{
    public function __construct(private readonly string $sdlPath, private readonly Resolvers $resolvers,
                                private readonly JwtVerifier $jwt) {}

    public function build(): Schema
    {
        $map = $this->resolvers->map();
        $schema = BuildSchema::build((string) file_get_contents($this->sdlPath), function (array $config) {
            $name = $config['name'];
            if ($name === 'ProductAttributes') {
                $config['resolveType'] = fn (array $v) => Resolvers::attributesType($v);
            }
            if (str_ends_with($name, 'Attributes') && $name !== 'ProductAttributes') {
                $config['resolveField'] = fn (array $v, $args, $ctx, $info) => Resolvers::attributeField($v, $info->fieldName);
            }
            return $config;
        });

        foreach ($schema->getTypeMap() as $type) {
            if (!$type instanceof ObjectType || str_starts_with($type->name, '__')) { continue; }
            foreach ($type->getFields() as $field) {
                $roles = $this->authRoles($field->astNode?->directives ?? []);
                $resolver = $map[$type->name][$field->name] ?? null;
                if ($resolver === null && $roles === null) {
                    continue;   // résolveur par défaut de graphql-php (ou resolveField du type)
                }
                $resolver ??= $field->resolveFn ?? fn ($root) => is_array($root) ? ($root[$field->name] ?? null) : null;
                $field->resolveFn = $roles === null ? $resolver : function ($root, $args, $ctx, $info) use ($resolver, $roles) {
                    try {
                        $this->jwt->requireRole($ctx['principal'], $roles, null, 'GRAPHQL', $info->parentType->name . '.' . $info->fieldName);
                    } catch (AccessDenied $e) {
                        throw new ClientError('Accès refusé', extensions: ['code' => 'FORBIDDEN']);
                    }
                    return $resolver($root, $args, $ctx, $info);
                };
            }
        }
        return $schema;
    }

    /**
     * @param iterable<DirectiveNode> $directives
     * @return list<string>|null rôles en minuscules, ou null si pas de @auth
     */
    private function authRoles(iterable $directives): ?array
    {
        foreach ($directives as $d) {
            if ($d->name->value === 'auth') {
                $list = $d->arguments[0]->value;
                if (!$list instanceof ListValueNode) { return []; }
                $roles = [];
                foreach ($list->values as $v) {
                    if ($v instanceof EnumValueNode) { $roles[] = strtolower($v->value); }
                }
                return $roles;
            }
        }
        return null;
    }
}
