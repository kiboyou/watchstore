/*
 * Tests unitaires de lib/format.ts (Vitest, Node sans DOM) : lancés par `npm test` (vitest run).
 * Environnement « node » fixé dans vite.config.ts (test.environment) : aucun DOM nécessaire.
 * Vérifie : euros() et int() (« - » si absent, séparateurs fr-FR), count() (« 100+ » pour une liste plafonnée),
 * ago() aux bornes (à l'instant, s, min, h) et la présence d'un libellé ALERT_TYPE pour chaque type d'alerte émis
 * par les jobs Spark (CHECK de analytics.alerts, data/databases/postgres/sql/05_analytics.sql).
 */
import { describe, expect, it } from "vitest";
import { ago, ALERT_TYPE, count, euros, int } from "./format";

// fr-FR utilise des espaces insécables (U+00A0, U+202F) : on les normalise pour comparer
const plain = (s: string) => s.replace(/[  ]/g, " ");

describe("format", () => {
  it("euros : centimes en euros, « - » si absent", () => {
    expect(plain(euros(123456))).toBe("1 234,56 €");
    expect(euros(null)).toBe("-");
    expect(euros(undefined)).toBe("-");
  });

  it("int et count : « 100+ » seulement si la liste est tronquée", () => {
    expect(plain(int(12345))).toBe("12 345");
    expect(int(null)).toBe("-");
    expect(count(42)).toBe("42");
    expect(count(100, false)).toBe("100");
    expect(count(100, true)).toBe("100+");
  });

  it("ago : à l'instant, secondes, minutes, heures", () => {
    const now = Date.parse("2026-11-05T12:00:00Z");
    const before = (s: number) => new Date(now - s * 1000).toISOString();
    expect(ago(before(3), now)).toBe("à l'instant");
    expect(ago(before(12), now)).toBe("il y a 12 s");
    expect(ago(before(180), now)).toBe("il y a 3 min");
    expect(ago(before(7200), now)).toBe("il y a 2 h");
  });

  it("ALERT_TYPE : un libellé pour chaque type d'alerte Spark", () => {
    const types = ["low_stock", "payment_failure_spike", "order_peak", "abandoned_cart", "warehouse_saturation",
      "fraud_repeated_refusals", "fraud_multiple_cards", "fraud_order_burst", "fraud_abnormal_amount"];
    for (const t of types) expect(ALERT_TYPE[t], t).toBeTruthy();
  });
});
