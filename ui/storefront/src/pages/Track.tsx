/*
 * Suivi de commande sans compte (route /suivi?email=...&ref=...).
 * Appel : api.lookup(email, ref) -> GET /api/orders/lookup : l'e-mail ET la référence doivent correspondre
 *   (sinon 404 ; limite de débit par IP et par e-mail côté shop, 429 au-delà).
 * Affiche : statut (format.ts ORDER_STATUS), frise paid > preparing > shipped > delivered, adresse et livraison (livreur,
 *   code à 4 chiffres à donner au livreur tant que la livraison est en cours), lignes et total ; erreurs : ErrorState.
 *   Recherche lancée d'emblée si les deux paramètres sont dans l'URL (liens de Confirmation et Account).
 */
import { useSearchParams } from "@solidjs/router";
import { createSignal, For, onMount, Show } from "solid-js";
import { api, type Tracking } from "../api";
import { ErrorState } from "../components/ErrorState";
import { I, Icon } from "../icons";
import { date, euros, ORDER_STATUS } from "../format";

const STEPS = ["paid", "preparing", "shipped", "delivered"];

/** Suivi sans compte : l'e-mail ET la référence de commande doivent correspondre. */
export default function Track() {
  const [q] = useSearchParams();
  const [email, setEmail] = createSignal((q.email as string) ?? "");
  const [ref, setRef] = createSignal((q.ref as string) ?? "");
  const [order, setOrder] = createSignal<Tracking | null>(null);
  const [error, setError] = createSignal<unknown>(null);
  const [busy, setBusy] = createSignal(false);

  async function find(e?: SubmitEvent) {
    e?.preventDefault();
    if (!email().trim() || !ref().trim()) return;
    setBusy(true); setError(null);
    try { setOrder(await api.lookup(email().trim(), ref().trim())); } catch (x) { setOrder(null); setError(x); } finally { setBusy(false); }
  }
  onMount(() => { if (email() && ref()) void find(); });
  const stepIndex = () => STEPS.indexOf(order()?.status ?? "");

  return (
    <section class="section narrow">
      <h1>Suivre ma commande</h1>
      <p class="muted">Saisissez l'e-mail utilisé lors de l'achat et la référence reçue (ex. WS-2026-000123).</p>
      <form class="inline-form" onSubmit={find}>
        <input type="email" placeholder="Votre e-mail" value={email()} onInput={(e) => setEmail(e.currentTarget.value)} required aria-label="E-mail" title="E-mail utilisé lors de la commande" />
        <input placeholder="Référence de commande" value={ref()} onInput={(e) => setRef(e.currentTarget.value)} required aria-label="Référence de commande" title="Référence affichée après le paiement" />
        <button class="btn" disabled={busy()} title="Rechercher la commande">{busy() ? "Recherche…" : "Suivre"}</button>
      </form>
      <Show when={error()}><ErrorState compact error={error()} onRetry={() => void find()} /></Show>
      <Show when={order()}>{(o) =>
        <article class="track">
          <header><div><span class="eyebrow">Commande</span><h2>{o().order_ref}</h2><span class="muted small">Passée le {date(o().created_at)}</span></div>
            <span class={`status ${o().status}`} title="État actuel de la commande">{ORDER_STATUS[o().status] ?? o().status}</span></header>
          <Show when={stepIndex() >= 0}>
            <ol class="steps">
              <For each={STEPS}>{(s, i) => <li class={i() <= stepIndex() ? "on" : ""} title={ORDER_STATUS[s]}><span />{ORDER_STATUS[s]}</li>}</For>
            </ol>
          </Show>
          <DeliveryInfo o={o()} />
          <ul class="track-lines">
            <For each={o().lines ?? []}>{(l) => <li><span>{l.product_name ?? l.product_id} × {l.quantity}</span><b>{euros(l.unit_price_cents * l.quantity)}</b></li>}</For>
          </ul>
          <div class="sum total"><span>Total</span><b>{euros(o().total_cents)}</b></div>
        </article>}
      </Show>
    </section>
  );
}

/** Livraison : adresse, livreur et code à 4 chiffres à donner au livreur (seul preuve de remise acceptée). */
function DeliveryInfo(props: { o: Tracking }) {
  const d = () => props.o.delivery;
  const addr = () => [props.o.ship_address, [props.o.ship_postal_code, props.o.ship_city].filter(Boolean).join(" ")].filter(Boolean).join(", ");
  return (
    <div class="delivery-box">
      <Show when={addr()}><p><Icon d={I.truck} size={18} /><span><b>Livraison à</b> {addr()}</span></p></Show>
      <Show when={d()?.status === "assigned" && d()?.code}>
        <div class="delivery-code" role="note">
          <span>Code à donner au livreur{d()!.courier_name ? ` (${d()!.courier_name})` : ""}</span>
          <strong aria-label={`Code ${d()!.code!.split("").join(" ")}`}>{d()!.code}</strong>
          <small class="muted">Votre colis n'est remis qu'en échange de ce code. Ne le communiquez qu'au livreur, à la livraison.</small>
        </div>
      </Show>
      <Show when={d()?.status === "delivered"}>
        <p class="ok"><Icon d={I.check} size={18} /><span>Livrée le {date(d()!.closed_at!)}{d()!.courier_name ? ` par ${d()!.courier_name}` : ""}.</span></p>
      </Show>
      <Show when={d() && ["failed", "locked"].includes(d()!.status)}>
        <p class="warn-text"><Icon d={I.alert} size={18} /><span>La livraison n'a pas pu être effectuée. Un nouveau passage va être organisé ; un nouveau code s'affichera ici.</span></p>
      </Show>
    </div>
  );
}
