/*
 * Appels à l'API de la boutique (service shop, relayé sous /api par Nginx). Les cookies de session suivent
 * (credentials: same-origin : cookie HttpOnly ws_session posé par shop, jamais lisible en JavaScript).
 * Types : Product (champs GraphQL du catalogue + available), Account, OrderSummary.
 * call() : préfixe /api, JSON, délai maximal 20 s ; 204 -> undefined. Erreurs : ApiError(status, code, message,
 *   fields, retryAfter) : message en français de shop s'il existe, sinon message par statut (réseau 0, délai 408,
 *   429 avec Retry-After, 5xx) ; 422 de validation FastAPI -> fields { champ: message } affiché sous chaque champ ;
 *   retryable vrai pour les pannes passagères (bouton Réessayer). errorMessage(e) pour toute erreur.
 * api : config, products, product, checkout, lookup, me, register, login, logout, myOrders
 *   (routes /api/... de services/shop-service/app/main.py).
 */

export type Attrs = Record<string, unknown> & { __typename: string };
export type Product = {
  productId: string; name: string; brand: string; collectionName: string | null; category: string; gender: string | null;
  description: string | null; tags: string[]; price: { cents: number }; currentPrice: { cents: number };
  images: { role: string; alt: string | null; url: string }[]; attributes: Attrs; available?: number;
};
export type Account = { email: string; first_name: string; last_name: string; created_at: string };
export type OrderSummary = { order_id: string; order_ref: string; status: string; total_cents: number; created_at: string };

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string,
              public fields: Record<string, string> = {}, public retryAfter?: number) { super(message); }
  /** Panne passagère (réseau, délai, 5xx, 429) : un bouton « Réessayer » a du sens. */
  get retryable() { return this.status === 0 || this.status === 429 || this.status >= 500; }
}

const TIMEOUT_MS = 20000;
// Messages par défaut quand le serveur n'en donne pas (réponse non JSON, passerelle en panne...)
const BY_STATUS: Record<number, string> = {
  0: "Connexion impossible. Vérifiez votre réseau et réessayez.",
  404: "Élément introuvable.",
  408: "Le serveur met trop de temps à répondre. Réessayez dans un instant.",
  413: "Les informations envoyées sont trop volumineuses.",
  422: "Certaines informations sont invalides : vérifiez les champs signalés.",
  429: "Trop de tentatives d'un coup. Patientez un instant puis réessayez.",
  500: "Une erreur est survenue de notre côté. Réessayez dans un instant.",
  502: "Le service est momentanément indisponible. Réessayez dans un instant.",
  503: "Le service est momentanément indisponible. Réessayez dans un instant.",
  504: "Le serveur met trop de temps à répondre. Réessayez dans un instant.",
};
const FIELD_LABELS: Record<string, string> = {
  email: "E-mail", first_name: "Prénom", last_name: "Nom", phone: "Téléphone", password: "Mot de passe",
  address: "Adresse", postal_code: "Code postal", city: "Ville", country_code: "Pays",
};

/** Erreurs de validation FastAPI ({detail: [{loc, msg}]}) -> { champ: message } (le dernier élément de loc). */
function fieldErrors(detail: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  if (Array.isArray(detail)) for (const d of detail as { loc?: unknown[]; msg?: string }[]) {
    const k = String(d.loc?.[d.loc.length - 1] ?? "");
    if (k && !out[k]) out[k] = `${FIELD_LABELS[k] ?? "Valeur"} invalide`;
  }
  return out;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api${path}`, { credentials: "same-origin", signal: AbortSignal.timeout(TIMEOUT_MS), ...init,
                                     headers: { "Content-Type": "application/json", ...init.headers } });
  } catch (e) {
    const timeout = (e as Error).name === "TimeoutError";
    throw new ApiError(timeout ? 408 : 0, timeout ? "TIMEOUT" : "NETWORK", BY_STATUS[timeout ? 408 : 0]!);
  }
  if (r.status === 204) return undefined as T;
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const fields = fieldErrors(body.detail);
    const retry = Number(r.headers.get("Retry-After")) || undefined;
    let msg: string = body.message ?? BY_STATUS[r.status] ?? (r.status >= 500 ? BY_STATUS[500]! : "Une erreur est survenue, réessayez dans un instant.");
    if (r.status === 429 && retry) msg = `${msg.replace(/\.$/, "")} (environ ${retry > 90 ? `${Math.ceil(retry / 60)} min` : `${retry} s`}).`;
    throw new ApiError(r.status, body.code ?? (Object.keys(fields).length ? "VALIDATION" : "ERROR"), msg, fields, retry);
  }
  return body as T;
}

/** Message à afficher pour n'importe quelle erreur (ApiError, erreur JavaScript...). */
export const errorMessage = (e: unknown) => e instanceof ApiError ? e.message : "Une erreur inattendue est survenue. Réessayez.";

const post = <T>(path: string, data: unknown) => call<T>(path, { method: "POST", body: JSON.stringify(data) });

export type Tracking = {
  order_ref: string; status: string; total_cents: number; currency: string; created_at: string;
  lines: { product_id: string; product_name: string; quantity: number; unit_price_cents: number }[];
  history: { to_status: string; changed_at: string }[];
  ship_address: string | null; ship_postal_code: string | null; ship_city: string | null;
  delivery: { status: "assigned" | "delivered" | "failed" | "locked"; courier_name: string | null; code: string | null;
              assigned_at: string; closed_at: string | null } | null;
};

export const api = {
  config: () => call<{ stripe_publishable_key: string | null; payment_provider: "stripe" | "simulation" }>("/config"),
  products: (q: { category?: string; search?: string; sort?: string }) => {
    const p = new URLSearchParams(Object.entries(q).filter(([, v]) => v) as [string, string][]);
    return call<{ items: Product[]; total: number }>(`/products?${p}`);
  },
  product: (id: string) => call<Product>(`/products/${encodeURIComponent(id)}`),
  checkout: (data: unknown) => post<{ order_id: string; order_ref: string; status: string; total_cents: number }>("/checkout", data),
  lookup: (email: string, ref: string) => call<Tracking>(`/orders/lookup?${new URLSearchParams({ email, ref })}`),
  me: () => call<Account>("/account/me"),
  register: (d: { email: string; password: string; first_name: string; last_name: string }) => post<Account>("/account/register", d),
  login: (d: { email: string; password: string }) => post<Account>("/account/login", d),
  logout: () => post<void>("/account/logout", {}),
  myOrders: () => call<{ items: OrderSummary[] }>("/account/orders"),
};
