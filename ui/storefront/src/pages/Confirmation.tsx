/*
 * Page de confirmation (route /confirmation/:ref?email=...), affichée par Checkout.tsx après un paiement accepté.
 * Entrées : référence de commande (paramètre d'URL, ex. WS-2026-000123) et e-mail (?email=).
 * Affiche : remerciement, référence, lien vers le suivi pré-rempli (/suivi?ref=...&email=...) ; aux visiteurs non
 *   connectés, invitation à créer un compte avec le même e-mail (l'historique est rattaché par e-mail).
 * Aucun appel réseau.
 */
import { A, useParams, useSearchParams } from "@solidjs/router";
import { Show } from "solid-js";
import { store } from "../store";

export default function Confirmation() {
  const params = useParams();
  const [q] = useSearchParams();
  return (
    <section class="section narrow center">
      <div class="done-mark" aria-hidden="true">✓</div>
      <h1>Merci pour votre commande</h1>
      <p>Votre commande <b class="ref" title="Gardez cette référence pour suivre votre commande">{params.ref}</b> est confirmée.</p>
      <Show when={q.email}><p class="muted">Un récapitulatif est associé à <b>{q.email}</b>. Elle sera expédiée sous 48 h.</p></Show>
      <div class="hero-cta center">
        <A href={`/suivi?ref=${encodeURIComponent(params.ref ?? "")}&email=${encodeURIComponent((q.email as string) ?? "")}`} class="btn" title="Voir l'état de cette commande">Suivre ma commande</A>
        <A href="/montres" class="btn ghost">Continuer mes achats</A>
      </div>
      <Show when={!store.account()}>
        <p class="muted small">Créez un compte avec le même e-mail : vous y retrouverez cette commande et les suivantes. <A href="/compte" title="Créer un compte client">Créer mon compte</A></p>
      </Show>
    </section>
  );
}
