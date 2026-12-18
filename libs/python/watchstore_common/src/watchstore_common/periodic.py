"""Tâches de fond périodiques (réconciliation, purge...) lancées dans le lifespan d'un service.

Une erreur est journalisée puis la boucle continue : un passage raté est rejoué au suivant.
Usage :  task = start_periodic("reconcile", 60, job, logger)   ...   await stop_periodic(task)

Utilisé par orders (réconciliation des commandes pending, RECONCILE_INTERVAL_S) et inventory (libération des réservations
expirées, RESERVATION_SWEEP_INTERVAL_S). Premier passage décalé au hasard entre 50 % et 100 % de l'intervalle.
Logs émis : <nom>_started, <nom>_disabled (intervalle <= 0), <nom>_failed (type et détail de l'exception).
"""
import asyncio
import contextlib
import logging
import random
from collections.abc import Awaitable, Callable

from .logs import log


async def _loop(name: str, interval_s: float, job: Callable[[], Awaitable[object]], logger: logging.Logger) -> None:
    await asyncio.sleep(interval_s * random.uniform(0.5, 1.0))   # démarrage décalé : les réplicas ne passent pas en même temps
    while True:
        try:
            await job()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001  (une tâche de fond ne doit jamais mourir)
            log(logger, logging.ERROR, f"{name}_failed", error=type(exc).__name__, detail=str(exc)[:500])
        await asyncio.sleep(interval_s)


def start_periodic(name: str, interval_s: float, job: Callable[[], Awaitable[object]], logger: logging.Logger) -> asyncio.Task | None:
    """interval_s <= 0 désactive la tâche (utile en test ou pour un réplica dédié)."""
    if interval_s <= 0:
        log(logger, logging.INFO, f"{name}_disabled")
        return None
    log(logger, logging.INFO, f"{name}_started", interval_s=interval_s)
    return asyncio.create_task(_loop(name, interval_s, job, logger), name=name)


async def stop_periodic(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
