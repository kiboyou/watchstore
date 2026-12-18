<?php
/**
 * Route métier unique du service : POST /v1/catalog/graphql (publiée par Traefik, middleware api-chain).
 *
 * Entrées : en-tête Authorization (JWT RS256 vérifié par JwtVerifier), corps JSON {query, variables, operationName}.
 * Sorties : JSON {data, errors} de graphql-php, HTTP 200 même pour une erreur métier ; HTTP 401 avec
 *           errors[0].extensions.code = UNAUTHENTICATED si le jeton est absent, expiré ou invalide.
 * Construit le contexte GraphQL : principal (rôles, lus par SchemaFactory), service_headers (fonction qui
 * obtient le jeton du compte technique svc-catalog par ServiceToken, appelée par Resolvers seulement avant
 * un appel à Stock ou Commandes, une fois au plus par requête) et stock_cache (stock lu une fois par produit).
 * Une lecture qui ne touche ni stock ni totalAvailable fonctionne donc sans Auth.
 * Le nom d'opération est posé sur le span courant (graphql.operation.name, visible dans Jaeger).
 */
declare(strict_types=1);

namespace App\Controller;

use App\GraphQL\SchemaFactory;
use GraphQL\Error\DebugFlag;
use GraphQL\GraphQL;
use OpenTelemetry\API\Trace\Span;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\Routing\Attribute\Route;
use WatchStore\Common\AccessDenied;
use App\Infra\ServiceToken;
use WatchStore\Common\JwtVerifier;

final class GraphQLController
{
    public function __construct(private readonly SchemaFactory $schemas, private readonly JwtVerifier $jwt,
                                private readonly ServiceToken $serviceToken) {}

    #[Route('/v1/catalog/graphql', methods: ['POST'])]
    public function __invoke(Request $request): JsonResponse
    {
        try {
            $principal = $this->jwt->verify($request->headers->get('Authorization'), 'POST', '/v1/catalog/graphql');
        } catch (AccessDenied $e) {
            return new JsonResponse(['errors' => [['message' => $e->reason, 'extensions' => ['code' => $e->errorCode()]]]], $e->httpCode);
        }
        $body = json_decode($request->getContent(), true) ?? [];
        if (is_string($body['operationName'] ?? null)) {
            // Visible dans Jaeger : distingue « products » de « launchBlackFriday » sur la même route.
            Span::getCurrent()->setAttribute('graphql.operation.name', $body['operationName']);
        }
        $token = null;
        $context = [
            'principal' => $principal,
            // Les appels vers Stock et Commandes partent avec le jeton du compte technique svc-catalog,
            // demandé seulement si un résolveur en a besoin (Resolvers::serviceHeaders).
            'service_headers' => function () use (&$token): array {
                $token ??= $this->serviceToken->get();
                return ['Authorization' => 'Bearer ' . $token];
            },
            'stock_cache' => new \ArrayObject(),
        ];
        $result = GraphQL::executeQuery($this->schemas->build(), $body['query'] ?? '', null, $context, $body['variables'] ?? null);
        return new JsonResponse($result->toArray(DebugFlag::NONE));
    }
}
