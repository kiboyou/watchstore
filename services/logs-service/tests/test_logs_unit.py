"""Tests unitaires du service Logs, sans Loki, sans Kafka et sans base (fonctions pures de app/).

Couvre : construction LogQL depuis des filtres valides (logql.build) et refus des filtres invalides ou des tentatives
d'injection (InvalidFilter) ; masquage des emails, jetons Bearer, JWT, numéros de carte et mots de passe, avec l'exception
des comptes @watchstore.local ; détection d'une entrée d'audit falsifiée (audit_chain.verify > broken_at_id).
Lancement : cd services/logs-service && JWT_PUBLIC_KEY_PATH=/dev/null pytest -q.
"""
import pytest
from app.security.masking import mask
from app.services import logql
from app.services.audit_chain import GENESIS, entry_hash, from_log_record, verify


def test_requete_logql_construite_depuis_des_filtres_valides():
    q = logql.build(logql.LogFilter(services=["orders", "catalog"], levels=["error"], category="audit", text='say "hi"'))
    assert q == '{project="watchstore", service=~"orders|catalog", level=~"error"} |= "say \\"hi\\"" | json | category="audit"'


@pytest.mark.parametrize("f", [
    logql.LogFilter(services=['orders"} |= "x']),          # tentative d'injection LogQL
    logql.LogFilter(levels=["panic"]),
    logql.LogFilter(trace_id="pas-un-trace-id"),
    logql.LogFilter(category="tout"),
])
def test_filtres_refuses(f):
    with pytest.raises(logql.InvalidFilter):
        logql.build(f)


def test_masquage():
    s = mask('client jean.dupont@gmail.com, Authorization: Bearer eyJhbGc.abc.def, carte 4242 4242 4242 4242, "password": "secret"')
    assert "gmail" not in s and "eyJ" not in s and "4242 4242" not in s and '"secret"' not in s
    assert "admin@watchstore.local" in mask("admin@watchstore.local")       # compte interne : conservé


def _chain(records):
    rows, prev = [], GENESIS
    for i, rec in enumerate(records, 1):
        e = from_log_record(rec)
        h = entry_hash(prev, e)
        rows.append({**e, "id": i, "prev_hash": prev, "hash": h})
        prev = h
    return rows


def test_chaine_d_audit_detecte_une_modification():
    recs = [{"ts": f"2026-10-25T10:00:0{i}Z", "service": "auth", "language": "python", "category": "audit",
             "msg": "access_denied", "user_sub": "u-1", "http_code": 403} for i in range(3)]
    rows = _chain(recs)
    assert verify(rows) == {"valid": True, "checked": 3, "broken_at_id": None}
    rows[1]["http_code"] = 200                                         # falsification
    assert verify(rows) == {"valid": False, "checked": 1, "broken_at_id": 2}
