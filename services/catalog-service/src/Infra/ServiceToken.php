<?php
/**
 * Jeton d'accès du compte technique svc-catalog pour les appels internes vers Stock et Commandes.
 *
 * Entrées : AUTH_URL et SVC_CATALOG_API_KEY (environnement), connexion Redis partagée.
 * Sortie : un JWT (rôle service_account, scopes inventory:init et orders:exists attribués par Auth).
 * Fonctionnement : lecture de la clé Redis svc-token:catalog ; sinon POST AUTH_URL/v1/auth/token
 * {client_id, api_key} (timeout 3 s), puis mise en cache pour expires_in - 60 secondes.
 * Appelé à la demande (fonction service_headers du contexte de GraphQLController), seulement quand un
 * résolveur appelle Stock ou Commandes : Auth injoignable et cache vide = erreur DEPENDENCY_UNAVAILABLE
 * sur ce champ (Resolvers::serviceHeaders), les autres champs répondent.
 */
declare(strict_types=1);

namespace App\Infra;

use Symfony\Component\HttpClient\HttpClient;

/**
 * Jeton court du compte technique svc-catalog (rôle service_account), obtenu auprès d'Auth
 * et mis en cache dans Redis jusqu'à une minute avant son expiration.
 */
final class ServiceToken
{
    public function __construct(private readonly \Redis $redis) {}

    public function get(): string
    {
        $cached = $this->redis->get('svc-token:catalog');
        if (is_string($cached)) {
            return $cached;
        }
        $data = HttpClient::create(['timeout' => 3])->request('POST', getenv('AUTH_URL') . '/v1/auth/token', ['json' => [
            'client_id' => 'svc-catalog', 'api_key' => getenv('SVC_CATALOG_API_KEY'),
        ]])->toArray();
        $this->redis->setex('svc-token:catalog', max(1, $data['expires_in'] - 60), $data['access_token']);
        return $data['access_token'];
    }
}
