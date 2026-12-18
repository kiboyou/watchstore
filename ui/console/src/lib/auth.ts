/*
 * État d'authentification global. La session est gardée dans sessionStorage : elle survit à un rechargement
 * dans l'onglet courant et disparaît à sa fermeture. Le mot de passe n'est jamais stocké.
 * login() : POST /v1/auth/login {email, password} -> access_token, refresh_token, expires_in ; sub et roles sont lus
 * dans le payload du JWT (décodage base64url, sans vérification : la signature RS256 est vérifiée par la gateway et les API).
 * accessToken() : renvoie le jeton, ou le renouvelle par POST /v1/auth/refresh une minute avant expiration (JWT de 15 min) ;
 * refresh refusé -> logout(). Erreurs de login : réseau ou délai -> « Serveur injoignable », 429 -> « Trop de tentatives »,
 * 5xx -> « Service indisponible », autre code -> « Identifiants invalides ». courierOnly() : livreur sans autre rôle.
 * hasRole() ne sert qu'à l'affichage (onglets, boutons) : chaque API revérifie le rôle et répond 403.
 */
import { createSignal } from "solid-js";

export type Role = "admin" | "catalog_manager" | "analyst" | "logistics" | "courier" | "service_account";
type Session = { accessToken: string; refreshToken: string; sub: string; roles: Role[]; expiresAt: number };

const SESSION_KEY = "watchstore.auth.session";

function readSession(): Session | null {
  try {
    const raw = sessionStorage.getItem(SESSION_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<Session>;
    if (typeof value.accessToken !== "string" || typeof value.refreshToken !== "string" ||
        typeof value.sub !== "string" || !Array.isArray(value.roles) ||
        !value.roles.every((role) => typeof role === "string") ||
        typeof value.expiresAt !== "number" || !Number.isFinite(value.expiresAt)) {
      sessionStorage.removeItem(SESSION_KEY);
      return null;
    }
    return value as Session;
  } catch {
    try { sessionStorage.removeItem(SESSION_KEY); } catch { /* sessionStorage indisponible */ }
    return null;
  }
}

function updateSession(value: Session | null) {
  setSession(value);
  try {
    if (value) sessionStorage.setItem(SESSION_KEY, JSON.stringify(value));
    else sessionStorage.removeItem(SESSION_KEY);
  } catch { /* stockage indisponible : la session reste valable jusqu'au prochain rechargement */ }
}

const [session, setSession] = createSignal<Session | null>(readSession());
export { session };
let refreshTask: Promise<string | null> | null = null;

export const hasRole = (...roles: Role[]) => !!session()?.roles.some((r) => roles.includes(r));
/** Livreur sans autre rôle : il ne voit que ses livraisons (pas d'alertes, pas de compteurs). */
export const courierOnly = () => hasRole("courier") && !hasRole("admin", "catalog_manager", "analyst", "logistics");

function claims(jwt: string): { sub: string; roles: Role[] } {
  const payload = JSON.parse(atob(jwt.split(".")[1]!.replace(/-/g, "+").replace(/_/g, "/")));
  return { sub: payload.sub, roles: payload.roles ?? [] };
}

export async function login(email: string, password: string): Promise<string | null> {
  let r: Response;
  try {
    r = await fetch("/v1/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }),
                                        signal: AbortSignal.timeout(15000) });
  } catch {
    return "Serveur injoignable : vérifiez votre connexion (ou que la plateforme est démarrée) puis réessayez";
  }
  if (!r.ok) return r.status === 429 ? "Trop de tentatives, réessayez plus tard"
    : r.status >= 500 ? "Service de connexion momentanément indisponible, réessayez dans un instant" : "Identifiants invalides";
  const t = await r.json();
  updateSession({ accessToken: t.access_token, refreshToken: t.refresh_token, ...claims(t.access_token), expiresAt: Date.now() + t.expires_in * 1000 });
  return null;
}

export function logout() {
  updateSession(null);
}

/** Renouvelle le jeton une minute avant son expiration (JWT de 15 min). */
export async function accessToken(): Promise<string | null> {
  const s = session();
  if (!s) return null;
  if (Date.now() < s.expiresAt - 60_000) return s.accessToken;
  if (!refreshTask) {
    refreshTask = (async () => {
      const r = await fetch("/v1/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: s.refreshToken }) });
      if (!r.ok) { logout(); return null; }
      const t = await r.json();
      updateSession({ ...s, accessToken: t.access_token, refreshToken: t.refresh_token, expiresAt: Date.now() + t.expires_in * 1000 });
      return t.access_token as string;
    })();
  }
  try { return await refreshTask; }
  finally { refreshTask = null; }
}
