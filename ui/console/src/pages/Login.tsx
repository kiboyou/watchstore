/*
 * Écran de connexion, affiché par App.tsx tant qu'il n'y a pas de session.
 * Soumission : login() de lib/auth.ts (POST /v1/auth/login) ; messages : identifiants invalides, trop de tentatives
 * (429, limite du service auth), service d'authentification injoignable.
 * Mise en page : carte centrée (Logo, « Bon retour »), bouton ThemeButton en haut à droite, styles dans layout.css.
 * Les comptes de démonstration (créés par seed-auth, mot de passe DEMO_PASSWORD du .env) ne sont plus listés à l'écran.
 * « Mot de passe oublié ? » : simple aide (pas d'appel réseau) renvoyant vers l'administrateur (Comptes & accès).
 * Confort : dernier e-mail retenu dans localStorage (clé watchstore.email ; jamais le mot de passe ni le jeton),
 * bouton œil Afficher / Masquer le mot de passe, avertissement « Majuscules verrouillées », Spinner pendant l'envoi.
 */
import { createSignal, Show } from "solid-js";
import { Logo, ThemeButton } from "../components/Brand";
import { Spinner } from "../components/Loader";
import { login } from "../lib/auth";

const REMEMBER = "watchstore.email";
const remembered = () => { try { return localStorage.getItem(REMEMBER) ?? ""; } catch { return ""; } };
const EYE = "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z";
const EYE_OFF = "M3 3l18 18M10.6 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6C3.8 8.4 2 12 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6M9.9 9.9a3 3 0 0 0 4.2 4.2";

/** Connexion : carte centrée (comptes créés par seed-auth, mot de passe = DEMO_PASSWORD du .env). */
export default function Login() {
  const [email, setEmail] = createSignal(remembered());
  const [password, setPassword] = createSignal("");
  const [show, setShow] = createSignal(false);
  const [caps, setCaps] = createSignal(false);
  const [busy, setBusy] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);
  const [forgot, setForgot] = createSignal(false);
  let pwd!: HTMLInputElement;

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    const err = await login(email().trim(), password()).catch(() => "Service d'authentification injoignable, réessayez dans un instant");
    setBusy(false);
    if (err) { setError(err); setPassword(""); pwd.focus(); return; }
    try { localStorage.setItem(REMEMBER, email().trim()); } catch { /* confort seulement */ }
  }

  return (
    <div class="auth">
      <ThemeButton class="auth-theme" />
      <section class="auth-card" aria-labelledby="login-title">
        <span class="brand" title="WatchStore, console d'exploitation"><Logo /><span>WatchStore</span></span>
        <h1 id="login-title">Bon retour <span class="wave" role="img" aria-label="main qui salue">👋</span></h1>
        <p class="sub">Connectez-vous à la console d'exploitation</p>
        <form onSubmit={submit}>
          <div>
            <label for="email">Adresse e-mail</label>
            <input id="email" type="email" autocomplete="username" placeholder="prenom.nom@watchstore.local" required title="E-mail de votre compte WatchStore"
              value={email()} onInput={(e) => setEmail(e.currentTarget.value)} />
          </div>
          <div>
            <label for="password">Mot de passe</label>
            <div class="pwd-field">
              <input id="password" ref={pwd} type={show() ? "text" : "password"} autocomplete="current-password" required title="Votre mot de passe (12 caractères minimum)"
                value={password()} onInput={(e) => setPassword(e.currentTarget.value)}
                onKeyUp={(e) => setCaps(e.getModifierState("CapsLock"))} aria-describedby="caps" />
              <button type="button" class="reveal" onClick={() => setShow(!show())} aria-label={show() ? "Masquer le mot de passe" : "Afficher le mot de passe"} title={show() ? "Masquer le mot de passe" : "Afficher le mot de passe"} aria-pressed={show()}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={show() ? EYE_OFF : EYE} /></svg>
              </button>
            </div>
            <Show when={caps()}><p id="caps" class="warn-text">Majuscules verrouillées</p></Show>
          </div>
          <Show when={error()}><p class="error" role="alert">{error()}</p></Show>
          <button type="submit" class="submit" disabled={busy()} aria-busy={busy()} title="Se connecter à la console">
            <Show when={busy()} fallback="Se connecter"><Spinner /> Connexion…</Show>
          </button>
        </form>
        <button type="button" class="forgot" aria-expanded={forgot()} onClick={() => setForgot(!forgot())} title="Que faire si j'ai oublié mon mot de passe ?">
          Mot de passe oublié ?
        </button>
        <Show when={forgot()}>
          <p class="forgot-help" role="status">
            Les comptes de la console sont gérés par l'administrateur : demandez-lui de réinitialiser votre mot de passe
            (menu <b>Comptes & accès</b>, bouton clé). Vous recevrez un nouveau mot de passe de 12 caractères minimum.
          </p>
        </Show>
      </section>
    </div>
  );
}
