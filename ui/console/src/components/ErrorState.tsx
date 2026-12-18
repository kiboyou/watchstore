/*
 * Affichage commun des erreurs de la console.
 * ErrorState : bloc d'erreur (message lisible d'ApiProblem ou de toute erreur, code et statut en petit pour le support,
 *   bouton Réessayer si la panne est passagère) ; compact : bandeau dans un formulaire.
 * PageCrash : écran de secours de l'ErrorBoundary du Shell (App.tsx) quand un onglet plante (bug JavaScript) :
 *   l'erreur est affichée et journalisée dans la console du navigateur, l'onglet peut être relancé sans tout recharger.
 */
import { Show } from "solid-js";
import { ApiProblem, apiError } from "../api/client";

const ALERT = "M12 3 2 20h20zM12 10v4M12 17v.01";
const ico = (size = 22) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={ALERT} /></svg>
);

export function ErrorState(props: { error: unknown; onRetry?: () => void; title?: string; compact?: boolean }) {
  const p = () => (props.error instanceof ApiProblem ? props.error : null);
  const canRetry = () => props.onRetry && (!p() || p()!.retryable);
  return (
    <div class={`error-state ${props.compact ? "compact" : ""}`} role="alert">
      <span class="error-ico">{ico(props.compact ? 18 : 22)}</span>
      <div class="error-body">
        <Show when={!props.compact}><b>{props.title ?? "Impossible d'afficher ces données"}</b></Show>
        <span>{apiError(props.error)}</span>
        <Show when={p() && !props.compact}><small class="muted">Code {p()!.code}{p()!.status ? ` · HTTP ${p()!.status}` : ""}</small></Show>
      </div>
      <Show when={canRetry()}><button type="button" class="small" onClick={() => props.onRetry!()}>Réessayer</button></Show>
    </div>
  );
}

export function PageCrash(props: { error: unknown; reset: () => void }) {
  console.error(props.error);
  return (
    <section class="crash">
      <span class="error-ico big">{ico(34)}</span>
      <h2>Cet onglet a rencontré une erreur</h2>
      <p class="muted">{props.error instanceof Error ? props.error.message : String(props.error)}</p>
      <button onClick={() => props.reset()}>Relancer l'onglet</button>
    </section>
  );
}
