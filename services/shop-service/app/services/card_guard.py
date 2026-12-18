"""Anti-fraude par carte : une carte refusée 3 fois en 30 minutes est bloquée 30 minutes, quel que soit l'e-mail.

La carte est identifiée par son empreinte SHA-256 (calculée par le navigateur, payment.ts fingerprint) : le numéro
n'arrive jamais au serveur. Complète le blocage par client (alertes Spark fraud_detection, dashboard_client.is_blocked)
qui, lui, se contourne en changeant d'e-mail. Table shop.card_failures (sql/11_shop.sql) ; lignes de plus de 1 jour
purgées au passage. Paiement Stripe (pm_...) : pas d'empreinte, Stripe applique ses propres règles.
"""
MAX_FAILURES, WINDOW = 3, "30 minutes"


async def is_blocked(pool, fingerprint: str | None) -> bool:
    if not fingerprint:
        return False
    n = await pool.fetchval(f"SELECT count(*) FROM card_failures WHERE fingerprint = $1 AND failed_at > now() - interval '{WINDOW}'",
                            fingerprint)
    return n >= MAX_FAILURES


async def record_failure(pool, fingerprint: str | None) -> None:
    if not fingerprint:
        return
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("DELETE FROM card_failures WHERE failed_at < now() - interval '1 day'")
        await conn.execute("INSERT INTO card_failures (fingerprint) VALUES ($1)", fingerprint)
