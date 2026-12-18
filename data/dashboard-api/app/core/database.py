"""Connexion PostgreSQL du service Dashboard (rôle svc_analytics, search_path analytics).

Entrées : Settings.database_url (variable DATABASE_URL).
Sorties : pool asyncpg (1 à 5 connexions) rangé par main.py dans app.state.pool.
"""
import asyncpg

from .config import Settings


async def create_pool(settings: Settings) -> asyncpg.Pool:
    return await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
