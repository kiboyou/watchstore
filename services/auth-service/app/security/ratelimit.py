"""Limitation des tentatives de connexion, partagée par toutes les instances du service (Redis).

Entrée : une clé « email|ip » fournie par services/auth_service.py (POST /v1/auth/login).
Mécanisme : compteur Redis login-attempts:<clé> incrémenté à chaque tentative (réussie ou non) ; l'expiration
(LOGIN_WINDOW_SECONDS, 60 s) est posée à la première tentative de la fenêtre (fenêtre fixe).
Sortie : allow() renvoie False au-delà de LOGIN_MAX_ATTEMPTS (5) ; le service répond alors 429 TOO_MANY_ATTEMPTS
et journalise login_rate_limited (category="audit")."""


class LoginRateLimiter:
    def __init__(self, redis, max_attempts: int, window_seconds: int):
        self.redis, self.max, self.window = redis, max_attempts, window_seconds

    async def allow(self, key: str) -> bool:
        k = f"login-attempts:{key}"
        n = await self.redis.incr(k)
        if n == 1:
            await self.redis.expire(k, self.window)
        return n <= self.max
