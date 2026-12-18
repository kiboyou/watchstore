/*
 * Page plein écran de l'assistante (route /assistant) : même conversation que la bulle flottante (chat.ts).
 * Colonne de gauche : ce que l'assistante sait faire et raccourcis ; à droite : ChatPanel (Assistant.tsx).
 * Si le service est arrêté (profil assistant non lancé), un message renvoie vers le suivi de commande et le compte.
 */
import { A } from "@solidjs/router";
import { onMount, Show } from "solid-js";
import { ChatPanel } from "../Assistant";
import { assistant } from "../chat";
import { I, Icon } from "../icons";
import { store } from "../store";

export default function AssistantPage() {
  onMount(() => void assistant.poll());
  return (
    <section class="section assistant-page">
      <aside class="assistant-side">
        <span class="eyebrow">Service client</span>
        <h1>Une question ? Léa vous répond.</h1>
        <p class="muted">Notre assistante connaît tout le catalogue, les prix et le stock en temps réel, la livraison, les retours,
          la garantie et l'entretien de vos montres.</p>
        <ul class="assistant-feats">
          <li><Icon d={I.search} size={18} />Trouver une montre selon vos critères et votre budget</li>
          <li><Icon d={I.truck} size={18} />Délais de livraison, retours et remboursements</li>
          <li><Icon d={I.bag} size={18} />{store.account() ? `Suivi de vos commandes, ${store.account()!.first_name}` : "Suivi de commande (connectez-vous, ou donnez la référence et l'e-mail)"}</li>
          <li><Icon d={I.shield} size={18} />Garantie, paiement et entretien</li>
        </ul>
        <Show when={assistant.messages().length}>
          <button class="btn ghost" onClick={() => assistant.clear()}><Icon d={I.trash} size={16} />Nouvelle conversation</button>
        </Show>
      </aside>
      <div class="assistant-main">
        <Show when={assistant.status() !== "off"} fallback={
          <div class="assistant-off"><h2>L'assistante est indisponible</h2>
            <p class="muted">Vous pouvez <A href="/suivi" class="link">suivre une commande</A> ou consulter <A href="/compte" class="link">votre compte</A>.</p></div>}>
          <ChatPanel />
        </Show>
      </div>
    </section>
  );
}
