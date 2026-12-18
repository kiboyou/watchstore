/*
 * Carte bancaire. Deux modes, choisis par le serveur (/api/config) :
 * - simulation : le numéro reste dans le navigateur ; on n'envoie que les 4 derniers chiffres et une empreinte SHA-256
 *   (elle permet à la détection de fraude de compter les cartes différentes, sans jamais connaître le numéro) ;
 * - Stripe (mode test) : le champ carte est un iframe Stripe ; on n'envoie que l'identifiant pm_... du moyen de paiement.
 * Fonctions : luhn (clé de contrôle), cardBrand (Visa, Mastercard, American Express : longueur, cryptogramme,
 *   groupement), formatCard (chiffres seulement, longueur bornée au réseau), cardComplete, expiryOk (MM/AA non dépassé),
 *   formatExpiry (mois 01 à 12 imposé à la frappe),
 *   fingerprint (SHA-256 hexadécimal de « watchstore:<chiffres> », 64 caractères, format attendu par shop),
 *   loadStripe (charge https://js.stripe.com/v3/ une seule fois ; seul script tiers autorisé par la CSP de nginx.conf).
 * Utilisé par pages/Checkout.tsx. Côté serveur : Payments (simulation : refus si la carte finit par 0000) ou Stripe.
 */

export const digits = (s: string) => s.replace(/\D/g, "");

/** Clé de Luhn : écarte les fautes de frappe avant tout envoi. */
export function luhn(num: string) {
  const d = digits(num);
  if (d.length < 13 || d.length > 19) return false;
  let sum = 0;
  for (let i = 0; i < d.length; i++) {
    let n = Number(d[d.length - 1 - i]);
    if (i % 2) { n *= 2; if (n > 9) n -= 9; }
    sum += n;
  }
  return sum % 10 === 0;
}

export function expiryOk(mmYY: string) {
  const m = /^(\d{2})\s*\/\s*(\d{2})$/.exec(mmYY.trim());
  if (!m) return false;
  const month = Number(m[1]), year = 2000 + Number(m[2]);
  if (month < 1 || month > 12) return false;
  const now = new Date();
  return year > now.getFullYear() || (year === now.getFullYear() && month >= now.getMonth() + 1);
}

/** Réseau de la carte d'après ses premiers chiffres : longueur du numéro, du cryptogramme et groupement. */
export type Brand = { name: string; digits: number; cvc: number; groups: number[] };
const AMEX: Brand = { name: "American Express", digits: 15, cvc: 4, groups: [4, 6, 5] };
const BRANDS: [RegExp, Brand][] = [
  [/^3[47]/, AMEX],
  [/^4/, { name: "Visa", digits: 16, cvc: 3, groups: [4, 4, 4, 4] }],
  [/^(5[1-5]|2[2-7])/, { name: "Mastercard", digits: 16, cvc: 3, groups: [4, 4, 4, 4] }],
];
const DEFAULT: Brand = { name: "", digits: 16, cvc: 3, groups: [4, 4, 4, 4] };
export const cardBrand = (num: string): Brand => BRANDS.find(([re]) => re.test(digits(num)))?.[1] ?? DEFAULT;

/** Saisie bornée : chiffres seulement, longueur du réseau (16, ou 15 pour American Express), groupés (4-4-4-4 / 4-6-5). */
export function formatCard(s: string) {
  const b = cardBrand(s);
  let d = digits(s).slice(0, b.digits), out = "";
  for (const g of b.groups) { if (!d) break; out += (out ? " " : "") + d.slice(0, g); d = d.slice(g); }
  return out;
}
/** Numéro complet (longueur du réseau) et clé de Luhn juste. */
export const cardComplete = (num: string) => digits(num).length === cardBrand(num).digits && luhn(num);
/** MM/AA : « 4 » devient « 04 », un mois au-delà de 12 est refusé à la frappe. */
export function formatExpiry(s: string) {
  let d = digits(s).slice(0, 4);
  if (/^[2-9]$/.test(d)) d = `0${d}`;
  if (d.length >= 2 && (Number(d.slice(0, 2)) > 12 || d.slice(0, 2) === "00")) d = d.slice(0, 1);
  return d.length > 2 ? `${d.slice(0, 2)}/${d.slice(2)}` : d;
}

export async function fingerprint(num: string) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`watchstore:${digits(num)}`));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// ---- Stripe.js (chargé seulement si une clé publique de test est configurée)
type StripeCard = { mount: (el: HTMLElement) => void; on: (ev: string, cb: (e: any) => void) => void; destroy: () => void };
type Stripe = { elements: (o?: unknown) => { create: (t: string, o?: unknown) => StripeCard };
  createPaymentMethod: (o: unknown) => Promise<{ paymentMethod?: { id: string; card?: { last4: string } }; error?: { message: string } }> };

let loading: Promise<Stripe> | null = null;
export function loadStripe(key: string): Promise<Stripe> {
  loading ??= new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://js.stripe.com/v3/";
    s.onload = () => resolve((window as any).Stripe(key) as Stripe);
    s.onerror = () => { loading = null; reject(new Error("Stripe n'a pas pu être chargé")); };
    document.head.appendChild(s);
  });
  return loading;
}
