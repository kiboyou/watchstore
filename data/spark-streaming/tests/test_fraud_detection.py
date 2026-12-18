"""Fraude par client (équivalent de FraudDetectionTest) : règles de vitesse sur fenêtres glissantes et montant anormal."""
from conftest import MINUTE, event, raw_df
from jobs.common import valid
from jobs.fraud_detection import amount_step, velocity_rules, velocity_windows


def pay(kind, card, amount, at):
    return event(kind, at, customer_id="C1", card_fingerprint=card, amount_cents=amount)


def velocity(spark, messages):
    return velocity_rules([r.asDict() for r in velocity_windows(valid(raw_df(spark, messages))).collect()])


def test_refus_repetes(spark):
    out = velocity(spark, [pay("payment_refused", "F1", 5_000, i * MINUTE) for i in (1, 2, 3)])
    assert {a["alert_type"] for a in out} == {"fraud_repeated_refusals"}
    assert {a["severity"] for a in out} == {"critical"} and {a["subject_id"] for a in out} == {"C1"}
    assert len({a["alert_id"] for a in out}) == 1


def test_cartes_multiples_et_rafale(spark):
    cards = ["F1", "F2", "F3", "F1", "F2", "F3"]
    out = velocity(spark, [pay("payment_captured", c, 5_000, i * MINUTE) for i, c in enumerate(cards)])
    assert {a["alert_type"] for a in out} == {"fraud_multiple_cards", "fraud_order_burst"}


def test_rien_sous_les_seuils(spark):
    out = velocity(spark, [pay("payment_refused", "F1", 5_000, MINUTE), pay("payment_refused", "F2", 5_000, 2 * MINUTE),
                           pay("payment_captured", "F2", 5_000, 3 * MINUTE)])
    assert out == []


def test_meme_rafale_dans_plusieurs_fenetres_meme_identifiant(spark):
    out = velocity(spark, [pay("payment_refused", "F1", 5_000, i * MINUTE) for i in (5, 6, 7)])
    assert len(out) > 1 and len({a["alert_id"] for a in out}) == 1   # ON CONFLICT (alert_id) DO NOTHING : une seule en base


def amt(kind, amount, i):
    return {"event_id": f"e{i}", "event_type": kind, "customer_id": "C1", "time_ms": i * MINUTE, "amount": amount}


def test_montant_au_dessus_du_plafond():
    _, out = amount_step({}, [amt("payment_captured", 399_999, 1), amt("payment_captured", 400_000, 2)])
    assert len(out) == 1
    assert (out[0]["alert_type"], out[0]["severity"], out[0]["subject_id"]) == ("fraud_abnormal_amount", "warning", "C1")


def test_facteur_sur_le_panier_moyen_apres_trois_paiements_acceptes():
    st, out = amount_step({}, [amt("payment_captured", 10_000, 1), amt("payment_captured", 10_000, 2), amt("payment_refused", 90_000, 3)])
    assert out == []
    st, out = amount_step(st, [amt("payment_captured", 10_000, 4), amt("payment_captured", 50_000, 5)])
    assert out == []
    st, out = amount_step(st, [amt("payment_captured", 100_001, 6)])   # 100 001 > 5 × 20 000
    assert len(out) == 1
