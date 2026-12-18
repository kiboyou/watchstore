/*
 * Compte client facultatif (route /compte), séparé des comptes de la console (schéma shop, pas de JWT).
 * Non connecté (Auth) : onglets connexion / création (POST /api/account/login ou /register, mot de passe ≥ 10 caractères) ;
 *   le serveur pose le cookie HttpOnly ws_session ; ?retour=commande renvoie ensuite vers /commande.
 * Connecté (Dashboard) : GET /api/account/orders = toutes les commandes passées avec cet e-mail, même en invité
 *   avant la création du compte (shop retrouve le client Orders par e-mail) ; lien « Suivre » vers /suivi ;
 *   déconnexion (POST /api/account/logout, session supprimée côté serveur).
 */
import { A, useNavigate, useSearchParams } from "@solidjs/router";
import { createResource, createSignal, For, Show } from "solid-js";
import { ErrorState } from "../components/ErrorState";
import { api, ApiError } from "../api";
import { date, euros, ORDER_STATUS } from "../format";
import { store } from "../store";

/** Compte client facultatif : connexion, création, et historique (toutes les commandes passées avec cet e-mail). */
export default function Account() {
  return <Show when={store.account()} fallback={<Auth />}>{(a) => <Dashboard name={a().first_name} />}</Show>;
}

function Dashboard(props: { name: string }) {
  const [orders, { refetch }] = createResource(() => api.myOrders());
  return (
    <section class="section narrow">
      <div class="section-head">
        <div><span class="eyebrow">Mon compte</span><h1>Bonjour {props.name}</h1></div>
        <button class="btn ghost" title="Se déconnecter de ce navigateur" onClick={async () => { await api.logout().catch(() => {}); store.setAccount(null); }}>Se déconnecter</button>
      </div>
      <h2 class="section-title">Mes commandes</h2>
      <Show when={!orders.loading} fallback={<div class="sk line tall" />}>
       <Show when={!orders.error} fallback={<ErrorState error={orders.error} title="Vos commandes ne s'affichent pas" onRetry={refetch} />}>
        <ul class="orders-list">
          <For each={orders()?.items} fallback={<li class="muted">Aucune commande pour l'instant. <A href="/montres">Découvrir nos montres</A></li>}>{(o) =>
            <li>
              <div><b>{o.order_ref}</b><small class="muted">{date(o.created_at)}</small></div>
              <span class={`status ${o.status}`}>{ORDER_STATUS[o.status] ?? o.status}</span>
              <b>{euros(o.total_cents)}</b>
              <A href={`/suivi?ref=${encodeURIComponent(o.order_ref)}&email=${encodeURIComponent(store.account()?.email ?? "")}`} class="link" title="Voir le détail et le suivi">Suivre</A>
            </li>}</For>
        </ul>
       </Show>
      </Show>
    </section>
  );
}

function Auth() {
  const navigate = useNavigate();
  const [q] = useSearchParams();
  const [mode, setMode] = createSignal<"login" | "register">("login");
  const [email, setEmail] = createSignal(""); const [pwd, setPwd] = createSignal("");
  const [first, setFirst] = createSignal(""); const [last, setLast] = createSignal("");
  const [error, setError] = createSignal<string | null>(null); const [busy, setBusy] = createSignal(false);

  async function submit(e: SubmitEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    try {
      const a = mode() === "login" ? await api.login({ email: email().trim(), password: pwd() })
        : await api.register({ email: email().trim(), password: pwd(), first_name: first().trim(), last_name: last().trim() });
      store.setAccount(a);
      if (q.retour === "commande") navigate("/commande");
    } catch (x) { setError((x as ApiError).message); } finally { setBusy(false); }
  }

  return (
    <section class="section auth">
      <div class="auth-card">
        <div class="tabs" role="tablist">
          <button role="tab" aria-selected={mode() === "login"} onClick={() => setMode("login")} title="J'ai déjà un compte">Se connecter</button>
          <button role="tab" aria-selected={mode() === "register"} onClick={() => setMode("register")} title="Créer un compte client">Créer un compte</button>
        </div>
        <p class="muted small">{mode() === "login" ? "Retrouvez vos commandes et commandez plus vite." : "Facultatif : vos commandes passées avec cet e-mail y apparaîtront automatiquement."}</p>
        <form onSubmit={submit}>
          <Show when={mode() === "register"}>
            <div class="row2">
              <label class="field"><span class="field-label">Prénom</span><input autocomplete="given-name" value={first()} onInput={(e) => setFirst(e.currentTarget.value)} required title="Votre prénom" /></label>
              <label class="field"><span class="field-label">Nom</span><input autocomplete="family-name" value={last()} onInput={(e) => setLast(e.currentTarget.value)} required title="Votre nom" /></label>
            </div>
          </Show>
          <label class="field"><span class="field-label">E-mail</span><input type="email" autocomplete="email" value={email()} onInput={(e) => setEmail(e.currentTarget.value)} required title="Votre adresse e-mail" /></label>
          <label class="field"><span class="field-label">Mot de passe</span>
            <input type="password" autocomplete={mode() === "login" ? "current-password" : "new-password"} minLength={mode() === "register" ? 10 : undefined}
              value={pwd()} onInput={(e) => setPwd(e.currentTarget.value)} required title={mode() === "register" ? "10 caractères minimum" : "Votre mot de passe"} />
            <Show when={mode() === "register"}><small class="muted">10 caractères minimum</small></Show>
          </label>
          <Show when={error()}><p class="alert" role="alert">{error()}</p></Show>
          <button class="btn block" disabled={busy()} title={mode() === "login" ? "Se connecter" : "Créer mon compte"}>
            {busy() ? "Un instant…" : mode() === "login" ? "Se connecter" : "Créer mon compte"}
          </button>
        </form>
        <p class="muted small center">Pas besoin de compte pour commander. <A href="/suivi" title="Suivre une commande sans compte">Suivre une commande</A></p>
      </div>
    </section>
  );
}
