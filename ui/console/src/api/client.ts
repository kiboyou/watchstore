/*
 * Clients typés : les chemins, paramètres et réponses viennent des contrats OpenAPI (npm run gen:api).
 * Entrées : types `paths` de ./generated/ (scripts/gen-api.mjs, depuis contracts/openapi/<service>.v1.yaml).
 * Sorties : ordersApi, inventoryApi, dashboardApi, logsApi, authApi (openapi-fetch, base /v1), apiError() et gql().
 * Middleware bearer : ajoute `Authorization: Bearer <jeton>` obtenu par accessToken() (lib/auth.ts, renouvelé si besoin).
 * La gateway Traefik route chaque appel vers le bon service selon le préfixe du chemin (/v1/orders, /v1/dashboard...).
 * gql() : POST /v1/catalog/graphql (service catalog, PHP), même jeton ; lève une Error si la réponse contient `errors`.
 * apiError() : extrait le `message` du format d'erreur commun {code, message, trace_id}.
 * need() : attend un appel openapi-fetch et renvoie ses données, ou lève ApiProblem (statut, code, message lisible par
 *   statut si le service n'en donne pas, erreurs 422 par champ, retryable pour un bouton Réessayer).
 */
import createClient, { type Middleware } from "openapi-fetch";
import { accessToken, logout, session } from "../lib/auth";
import type { paths as OrdersPaths } from "./generated/orders";
import type { paths as InventoryPaths } from "./generated/inventory";
import type { paths as DashboardPaths } from "./generated/dashboard";
import type { paths as LogsPaths } from "./generated/logs";
import type { paths as AuthPaths } from "./generated/auth";

const bearer: Middleware = {
  async onRequest({ request }) {
    const t = await accessToken();
    if (t) request.headers.set("Authorization", `Bearer ${t}`);
    return request;
  },
  onResponse({ response }) {
    // Un jeton refusé par la gateway (expiré/révoqué) doit quitter l'espace privé immédiatement.
    if (response.status === 401 && session()) logout();
    // Pendant une panne, un proxy peut renvoyer une page HTML au lieu du JSON du contrat : on la remplace par
    // une erreur 502 au format commun, pour que l'écran affiche « Service indisponible » au lieu de planter.
    if ((response.headers.get("content-type") ?? "").includes("text/html")) return unavailable();
    return response;
  },
};

const unavailable = () =>
  new Response(JSON.stringify({ code: "SERVICE_UNAVAILABLE", message: BY_STATUS[502] }),
    { status: 502, headers: { "Content-Type": "application/json" } });

function make<P extends {}>(base: string) {
  const c = createClient<P>({ baseUrl: base });
  c.use(bearer);
  return c;
}

// Tous les contrats partagent la base /v1 : la gateway route vers le bon service selon le préfixe du chemin.
export const ordersApi = make<OrdersPaths>("/v1");
export const inventoryApi = make<InventoryPaths>("/v1");
export const dashboardApi = make<DashboardPaths>("/v1");
export const logsApi = make<LogsPaths>("/v1");
export const authApi = make<AuthPaths>("/v1");

/** Erreur d'API levée par need() : statut HTTP, code du format commun, message lisible, erreurs par champ (422). */
export class ApiProblem extends Error {
  constructor(public status: number, public code: string, message: string, public fields: Record<string, string> = {}) { super(message); }
  get retryable() { return this.status === 0 || this.status === 429 || this.status >= 500; }
}
const BY_STATUS: Record<number, string> = {
  0: "Serveur injoignable : vérifiez votre connexion et réessayez.",
  401: "Session expirée : reconnectez-vous.",
  403: "Votre rôle ne permet pas cette action.",
  404: "Élément introuvable (il a peut-être été supprimé).",
  409: "Action impossible dans l'état actuel.",
  422: "Données invalides : vérifiez les champs signalés.",
  429: "Trop de requêtes : patientez quelques secondes.",
  500: "Erreur du serveur. Réessayez ; si elle persiste, consultez l'onglet Observabilité.",
  502: "Service momentanément indisponible. Réessayez dans un instant.",
  503: "Service momentanément indisponible. Réessayez dans un instant.",
  504: "Le service met trop de temps à répondre. Réessayez dans un instant.",
};

/** Résultat openapi-fetch -> données, ou ApiProblem avec un message lisible (message du service, sinon par statut).
 * Exemple : const rows = await need(ordersApi.GET("/deliveries")). */
export async function need<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  let r: { data?: T; error?: unknown; response: Response };
  try { r = await call; } catch { throw new ApiProblem(0, "NETWORK", BY_STATUS[0]!); }
  if (r.response.ok) return r.data as T;
  const e = (r.error ?? {}) as { code?: string; message?: string; detail?: { loc?: unknown[]; msg?: string }[] };
  const fields: Record<string, string> = {};
  if (Array.isArray(e.detail)) for (const d of e.detail) fields[String(d.loc?.[d.loc.length - 1] ?? "")] = d.msg ?? "invalide";
  const s = r.response.status;
  throw new ApiProblem(s, e.code ?? "HTTP_" + s, e.message ?? BY_STATUS[s] ?? (s >= 500 ? BY_STATUS[500]! : `Erreur ${s}`), fields);
}

/** Message lisible d'une erreur d'API ({code, message}) pour l'afficher à l'écran. */
export const apiError = (e: unknown) =>
  (e && typeof e === "object" && "message" in e ? String((e as { message: unknown }).message) : null) ?? "Erreur inattendue";

/** GraphQL du catalogue (PHP) : même jeton que les API REST. */
export async function gql<T>(query: string, variables: Record<string, unknown> = {}): Promise<T> {
  const t = await accessToken();
  const r = await fetch("/v1/catalog/graphql", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(t ? { Authorization: `Bearer ${t}` } : {}) },
    body: JSON.stringify({ query, variables }),
  });
  if (r.status === 401 && session()) logout();
  let body: { data?: T; errors?: { message: string }[] };
  try { body = await r.json(); } catch { throw new ApiProblem(r.status >= 500 ? r.status : 502, "SERVICE_UNAVAILABLE", BY_STATUS[502]!); }
  if (body.errors?.length) throw new Error(body.errors.map((e: { message: string }) => e.message).join(" ; "));
  return body.data as T;
}
