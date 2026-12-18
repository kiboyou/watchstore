"""Pic de commandes (équivalent de OrderPeakDetectorTest) : fenêtre 5 min, référence 30 min, facteur 3, plancher 20."""
from conftest import MINUTE
from jobs.order_peak import PeakDetector


def run(det, state, frm, to, orders):
    return det.step(state, [(i * MINUTE, orders) for i in range(frm, to + 1)])


def test_une_alerte_par_pic_et_rearmement():
    d = PeakDetector(5, 30, 3.0, 20)
    st, out = run(d, {}, 0, 39, 10)
    assert out == []
    st, out1 = run(d, st, 40, 44, 60)
    st, out2 = run(d, st, 45, 79, 10)
    alerts = out1 + out2
    assert len(alerts) == 1
    assert alerts[0]["alert_type"] == "order_peak" and alerts[0]["severity"] == "warning"
    assert alerts[0]["event_time_ms"] == 42 * MINUTE          # fin de la minute 41
    st, out3 = run(d, st, 80, 84, 60)
    assert len(out3) == 1


def test_pas_d_alerte_pendant_le_prechauffage():
    assert run(PeakDetector(5, 30, 3.0, 20), {}, 0, 4, 100)[1] == []


def test_minutes_sans_commande_et_plancher():
    d = PeakDetector(5, 30, 3.0, 20)
    st, out = d.step({}, [(0, 1)])
    st, out = run(d, st, 40, 40, 15)
    assert out == []
    st, out = run(d, st, 41, 41, 10)
    assert len(out) == 1
