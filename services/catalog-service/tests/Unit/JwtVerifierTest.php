<?php
/**
 * Tests unitaires de WatchStore\Common\JwtVerifier (libs/php/watchstore-common), avec une paire de clés RSA
 * générée pour le test (aucun service Auth requis).
 *
 * Cas couverts : jeton complet accepté ; jeton sans exp refusé en 401 invalid_token (même règle que
 * l'option require de PyJWT) ; jeton expiré refusé en expired_token ; jeton sans roles refusé en invalid_claims.
 * Lancement : vendor/bin/phpunit tests depuis services/catalog-service (extension openssl requise).
 */
declare(strict_types=1);

namespace App\Tests\Unit;

use Firebase\JWT\JWT;
use PHPUnit\Framework\TestCase;
use Psr\Log\NullLogger;
use WatchStore\Common\AccessDenied;
use WatchStore\Common\JwtVerifier;

final class JwtVerifierTest extends TestCase
{
    private static string $privateKey;
    private static string $publicKey;

    public static function setUpBeforeClass(): void
    {
        $key = openssl_pkey_new(['private_key_bits' => 2048, 'private_key_type' => \OPENSSL_KEYTYPE_RSA]);
        self::assertNotFalse($key);
        openssl_pkey_export($key, $private);
        self::$privateKey = (string) $private;
        self::$publicKey = (string) openssl_pkey_get_details($key)['key'];
    }

    /** @param array<string, mixed> $claims */
    private static function bearer(array $claims): string
    {
        return 'Bearer ' . JWT::encode($claims, self::$privateKey, 'RS256');
    }

    /** @return array<string, mixed> */
    private static function claims(): array
    {
        return ['iss' => 'watchstore-auth', 'aud' => ['watchstore'], 'sub' => 'u-1', 'roles' => ['admin'],
                'exp' => time() + 300];
    }

    private function reason(string $header): string
    {
        try {
            (new JwtVerifier(self::$publicKey, new NullLogger()))->verify($header);
        } catch (AccessDenied $e) {
            self::assertSame(401, $e->httpCode);
            return $e->reason;
        }
        self::fail('Le jeton aurait dû être refusé');
    }

    public function testJetonCompletAccepte(): void
    {
        $p = (new JwtVerifier(self::$publicKey, new NullLogger()))->verify(self::bearer(self::claims()));
        self::assertSame('u-1', $p->sub);
        self::assertSame(['admin'], $p->roles);
    }

    public function testJetonSansExpRefuse(): void
    {
        $claims = self::claims();
        unset($claims['exp']);
        self::assertSame('invalid_token', $this->reason(self::bearer($claims)));
    }

    public function testJetonExpireRefuse(): void
    {
        self::assertSame('expired_token', $this->reason(self::bearer(['exp' => time() - 600] + self::claims())));
    }

    public function testJetonSansRolesRefuse(): void
    {
        $claims = self::claims();
        unset($claims['roles']);
        self::assertSame('invalid_claims', $this->reason(self::bearer($claims)));
    }
}
