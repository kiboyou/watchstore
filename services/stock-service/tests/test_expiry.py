"""Tâche de fond : libération des réservations expirées (sans base : close_reservation et le pool sont des doubles).

Vérifie : expire_reservations() traite chaque réservation dans sa propre transaction, continue après une erreur et ne
compte que celles réellement passées à expired ; start_periodic survit aux erreurs et se désactive avec un intervalle nul.
Entrées : un Pool factice qui contrôle la requête SQL (status = 'active', expires_at < now()) et la taille de lot.
Lancement : cd services/stock-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q
"""
import asyncio
import logging
import os
from uuid import uuid4

os.environ.setdefault("JWT_PUBLIC_KEY_PATH", __file__)  # le contenu n'est pas utilisé par ce test
from app import main  # noqa: E402
from app.services import reservation_service  # noqa: E402
from watchstore_common.periodic import start_periodic, stop_periodic  # noqa: E402


class Pool:
    def __init__(self, rows):
        self.rows, self.args = rows, None

    async def fetch(self, sql, *a):
        assert "expires_at < now()" in sql and "status = 'active'" in sql
        self.args = a
        return self.rows


async def test_expire_libere_et_continue_apres_une_erreur(monkeypatch):
    rows = [{"reservation_id": uuid4(), "order_id": uuid4()} for _ in range(3)]
    main.app.state.pool = Pool(rows)
    seen = []

    async def fake_close(pool, reservation_id, to_status, event, extra=None):
        seen.append((reservation_id, to_status, event, extra["reason"]))
        if reservation_id == rows[0]["reservation_id"]:
            raise RuntimeError("verrou")                          # n'empêche pas les suivantes
        if reservation_id == rows[1]["reservation_id"]:
            return {"reservation_id": str(reservation_id), "status": "confirmed"}   # confirmée entre-temps
        return {"reservation_id": str(reservation_id), "status": "expired"}

    monkeypatch.setattr(reservation_service, "close_reservation", fake_close)
    assert await main.expire_reservations() == 1
    assert [s[1:] for s in seen] == [("expired", "stock_released", "expired")] * 3
    assert main.app.state.pool.args == (main.settings.reservation_sweep_batch_size,)


async def test_tache_periodique_survit_aux_erreurs():
    runs = []

    async def job():
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("base indisponible")

    task = start_periodic("test_job", 0.01, job, logging.getLogger("test"))
    for _ in range(100):
        if len(runs) >= 3:
            break
        await asyncio.sleep(0.01)
    await stop_periodic(task)
    assert len(runs) >= 3 and task.cancelled()


async def test_tache_desactivee_si_intervalle_nul():
    assert start_periodic("test_job", 0, lambda: None, logging.getLogger("test")) is None
    await stop_periodic(None)
