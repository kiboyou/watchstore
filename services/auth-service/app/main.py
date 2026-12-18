"""Service Auth (Python / FastAPI), point d'entrée HTTP. Contrat : contracts/openapi/auth.v1.yaml (ADR-013).

Entrées : /v1/auth/* (login, token, refresh : publiques via Traefik, middleware rate-limit seulement ; verify appelé par
Traefik ForwardAuth ; me) et /v1/admin/* (rôle admin, middleware api-chain).
Sorties : JWT RS256 (security/tokens.py), refresh token opaque à usage unique, en-têtes X-User-Sub / X-User-Roles pour Traefik.
Interagit avec : PostgreSQL schéma auth (repositories/user_repository.py, rôle svc_auth), Redis (security/ratelimit.py), clé privée /run/secrets/jwt_private.pem.
Règles : 5 tentatives de connexion par minute et par email + IP du client (429 ; IP réelle lue dans X-Forwarded-For posé
par Traefik, grâce à FORWARDED_ALLOW_IPS dans compose.yaml) ; même message d'erreur que le compte existe ou non ;
mot de passe de 12 caractères minimum ; garde-fou SELF_LOCKOUT (409) : un admin ne peut ni retirer son rôle admin,
ni désactiver ni supprimer son propre compte.
Chaque événement de sécurité est journalisé avec category="audit" : le collecteur de logs
l'envoie dans le journal d'audit infalsifiable du service Logs (ADR-020).
Ce module ne fait que créer l'application, ouvrir les ressources (lifespan) et inclure les routers : routes dans
routers/, règles dans services/, SQL dans repositories/."""
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
import redis.asyncio as aioredis
from watchstore_common.app_factory import create_app

from .core.config import settings
from .repositories.user_repository import UserStore
from .routers import admin, auth
from .security.ratelimit import LoginRateLimiter
from .security.tokens import TokenIssuer

app = create_app(settings, title="WatchStore Auth API")


@asynccontextmanager
async def lifespan(_):
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=10)
    app.state.store = UserStore(pool)
    app.state.issuer = TokenIssuer(Path(settings.jwt_private_key_path).read_text(), settings.jwt_key_id, settings.jwt_access_ttl_seconds)
    app.state.limiter = LoginRateLimiter(aioredis.from_url(settings.redis_url), settings.login_max_attempts, settings.login_window_seconds)
    yield
    await pool.close()

app.router.lifespan_context = lifespan
app.include_router(auth.router)
app.include_router(admin.router)
