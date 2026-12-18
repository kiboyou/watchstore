/*
 * Formatage d'affichage en français (fr-FR), partagé par les pages ; aucun appel réseau.
 * euros() : centimes -> « 1 234,56 € » ; dateTime(), ago() (« il y a 3 min ») ; pct() ; int() ; « - » si valeur absente ;
 * count(n, more) : compteur plafonné (« 100+ » quand la liste source est tronquée). Testé par format.test.ts (vitest).
 * Libellés : ORDER_STATUS (statuts de commande du service Orders), ALERT_TYPE (types d'alertes émis par les jobs Spark
 * de streaming/jobs, dont les quatre fraud_* de FraudDetectionJob) et SEVERITY (critical, warning, info).
 * À compléter quand un contrat ajoute un statut de commande ou un type d'alerte (sinon le code brut s'affiche).
 */
export const euros = (cents: number | null | undefined) =>
  cents == null ? "-" : (cents / 100).toLocaleString("fr-FR", { style: "currency", currency: "EUR" });
export const dateTime = (iso: string) => new Date(iso).toLocaleString("fr-FR");
export const pct = (v: number) => `${v.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} %`;
export const int = (v: number | null | undefined) => (v == null ? "-" : v.toLocaleString("fr-FR"));
/** Compteur issu d'une liste plafonnée (ex. 100 commandes) : « 100+ » si d'autres éléments existent au-delà. */
export const count = (n: number, more = false) => (more ? `${int(n)}+` : int(n));

/** « à l'instant », « il y a 12 s », « il y a 3 min », « il y a 2 h », puis la date. */
export function ago(iso: string, now = Date.now()) {
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 5) return "à l'instant";
  if (s < 60) return `il y a ${s} s`;
  if (s < 3600) return `il y a ${Math.floor(s / 60)} min`;
  if (s < 86_400) return `il y a ${Math.floor(s / 3600)} h`;
  return dateTime(iso);
}

export const ORDER_STATUS: Record<string, string> = { pending: "en attente", paid: "payée", preparing: "en préparation", shipped: "expédiée",
  delivered: "livrée", payment_failed: "paiement en échec", cancelled: "annulée" };

// Types émis par les jobs Spark Structured Streaming (data/spark-streaming/jobs) et niveaux de gravité
export const ALERT_TYPE: Record<string, string> = { low_stock: "Stock bas", payment_failure_spike: "Pic d'échecs de paiement",
  order_peak: "Pic de commandes", abandoned_cart: "Panier abandonné", warehouse_saturation: "Entrepôt saturé",
  fraud_repeated_refusals: "Fraude : refus répétés", fraud_multiple_cards: "Fraude : cartes multiples",
  fraud_abnormal_amount: "Fraude : montant anormal", fraud_order_burst: "Fraude : rafale de commandes" };
export const SEVERITY: Record<string, string> = { critical: "Critique", warning: "Attention", info: "Info" };
