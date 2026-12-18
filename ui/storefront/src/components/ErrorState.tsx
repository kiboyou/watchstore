/*
 * Affichage commun des erreurs de la boutique.
 * ErrorState : bloc « quelque chose n'a pas marché » (icône, message, bouton Réessayer si la panne est passagère),
 *   pour une liste ou une page qui n'a pas pu charger. compact : simple bandeau (dans un formulaire).
 * AppCrash : écran de secours de l'ErrorBoundary d'App.tsx (une page a planté : bug JavaScript), rechargement possible.
 */
import { A } from "@solidjs/router";
import { Show } from "solid-js";
import { ApiError, errorMessage } from "../api";
import { I, Icon } from "../icons";

export function ErrorState(props: { error: unknown; onRetry?: () => void; title?: string; compact?: boolean }) {
  const retry = () => props.onRetry && (!(props.error instanceof ApiError) || props.error.retryable);
  return (
    <div class={`error-state ${props.compact ? "compact" : ""}`} role="alert">
      <span class="error-icon" aria-hidden="true"><Icon d={I.alert} size={props.compact ? 18 : 26} /></span>
      <div>
        <Show when={!props.compact}><h3>{props.title ?? "Un problème est survenu"}</h3></Show>
        <p>{errorMessage(props.error)}</p>
        <Show when={retry()}><button type="button" class="btn ghost small-btn" onClick={() => props.onRetry!()}>Réessayer</button></Show>
      </div>
    </div>
  );
}

export function AppCrash(props: { error: unknown; reset: () => void }) {
  console.error(props.error);
  return (
    <section class="section narrow center-col">
      <span class="error-icon big" aria-hidden="true"><Icon d={I.alert} size={34} /></span>
      <h1>Cette page a rencontré un problème</h1>
      <p class="muted">Ce n'est pas de votre fait. Votre panier est conservé.</p>
      <div class="row-btns">
        <button class="btn" onClick={() => props.reset()}>Réessayer</button>
        <A href="/" class="btn ghost" onClick={() => props.reset()}>Retour à l'accueil</A>
      </div>
    </section>
  );
}
