"""Enveloppe, DLQ, identifiant d'alerte et état par micro-lot (jobs/common.py)."""
import hashlib
import json

from conftest import event, raw_df
from jobs.common import StateFiles, alert, alert_json, dead_letters, round_half_up, valid


def test_enveloppe_valide_et_dlq(spark):
    df = raw_df(spark, [event("payment_captured", 0, event_id="e1", amount_cents=100), "pas du json",
                        json.dumps({"event_id": "e2", "event_type": "x", "payload": {}})])
    ok = valid(df).collect()
    assert [r.event_id for r in ok] == ["e1"]
    assert json.loads(ok[0].payload) == {"amount_cents": 100}
    dlq = sorted(json.loads(r.value)["reason"] for r in dead_letters(df).collect())
    assert dlq == ["JSON illisible", "champ obligatoire manquant (event_id, event_time ou payload)"]
    assert any(json.loads(r.value)["raw"] == "pas du json" for r in dead_letters(df).collect())


def test_identifiant_deterministe():
    a = alert("low_stock", "warning", "WS-1", "e1", "m", 1_000)
    assert a["alert_id"] == hashlib.sha1(b"low_stock|WS-1|e1").hexdigest()
    assert alert("low_stock", "critical", "WS-1", "e1", "autre", 2_000)["alert_id"] == a["alert_id"]
    assert json.loads(alert_json(a)) == {"alertId": a["alert_id"], "alertType": "low_stock", "severity": "warning",
                                         "subjectId": "WS-1", "message": "m", "eventTime": "1970-01-01T00:00:01.000Z"}


def test_arrondi_demi_vers_le_haut():
    assert round_half_up(0.66665, 4) == 0.6667 and round_half_up(2 / 3, 4) == 0.6667 and round_half_up(0.125, 2) == 0.13


def test_etat_par_micro_lot_rejouable(spark, tmp_path):
    s = StateFiles(spark, str(tmp_path / "st"))
    assert s.load(0) == {}
    s.save(0, {"v": 0})
    s.save(1, {"v": 1})
    assert s.load(1) == {"v": 0}       # micro-lot 1 rejoué après une panne : repart de l'état du lot 0
    assert s.load(2) == {"v": 1}
