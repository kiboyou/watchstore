/*
 * Onglet « Mes livraisons » (route /mes-livraisons ; rôle courier) : la tournée du livreur, pensée pour le téléphone.
 * Lecture : GET /v1/deliveries/mine (livraisons en cours, puis terminées des dernières 24 h), rafraîchi toutes les 30 s.
 * Par livraison : client, adresse (lien vers la carte), téléphone (appel), nombre d'articles.
 * Valider : le client donne son code à 4 chiffres (affiché dans son suivi de commande) ; le livreur le saisit avec le
 *   nom de la personne qui reçoit le colis -> POST /v1/deliveries/{id}/confirm. Code faux : message avec les essais
 *   restants ; au 5e, la livraison est verrouillée et repart à la logistique.
 * Échec : motif (absent, adresse introuvable, refusé, autre) -> POST /v1/deliveries/{id}/fail ; la logistique réattribue.
 * Le livreur ne voit jamais le code : seul le client l'a. Erreurs : ErrorState (chargement) et message sous l'action.
 */
import { createResource, createSignal, For, onCleanup, onMount, Show } from "solid-js";
import { ApiProblem, need, ordersApi } from "../api/client";
import { ErrorState } from "../components/ErrorState";
import { Empty, Loading } from "../components/Loader";
import { ago } from "../lib/format";

type Delivery = { delivery_id: string; order_ref: string; status: string; attempts: number; assigned_at: string; closed_at: string | null;
  customer_name: string | null; customer_phone: string | null; ship_address: string | null; ship_postal_code: string | null;
  ship_city: string | null; country_code: string | null; items: number | null; recipient_name: string | null; note: string | null };
const REASONS = ["Client absent", "Adresse introuvable", "Colis refusé", "Accès impossible (digicode, portail)"];
const addr = (d: Delivery) => [d.ship_address, [d.ship_postal_code, d.ship_city].filter(Boolean).join(" ")].filter(Boolean).join(", ");

export default function Courier() {
  const [list, { refetch }] = createResource(async () => await need(ordersApi.GET("/deliveries/mine")) as unknown as Delivery[]);
  onMount(() => { const t = setInterval(() => { if (!list.error) refetch(); }, 30_000); onCleanup(() => clearInterval(t)); });
  const open = () => (list() ?? []).filter((d) => d.status === "assigned");
  const closed = () => (list() ?? []).filter((d) => d.status !== "assigned");
  return (
    <section class="courier">
      <h2>Mes livraisons <Show when={list()}><span class="pill">{open().length} à faire</span></Show></h2>
      <Show when={!list.error} fallback={<ErrorState error={list.error} title="Vos livraisons ne se chargent pas" onRetry={refetch} />}>
        <Show when={list()} fallback={<Loading label="Chargement de votre tournée" />}>
          <div class="courier-list">
            <For each={open()} fallback={<div class="card"><Empty loading={false}>Aucune livraison à faire pour le moment. La logistique vous en confiera ici.</Empty></div>}>{(d) =>
              <Stop d={d} onDone={refetch} />}</For>
          </div>
          <Show when={closed().length}>
            <h3 class="sub">Terminées (24 h)</h3>
            <ul class="list card">
              <For each={closed()}>{(d) =>
                <li><div><b>{d.order_ref}</b> · {d.customer_name}<small class="block muted">{addr(d)}</small></div>
                  <div class="right">{d.status === "delivered" ? <span class="ok">✓ Livrée</span> : <span class="bad">{d.status === "locked" ? "Verrouillée" : "Échec"}</span>}
                    <small class="block muted">{d.closed_at ? ago(d.closed_at) : ""}{d.recipient_name ? ` · ${d.recipient_name}` : d.note ? ` · ${d.note}` : ""}</small></div></li>}</For>
            </ul>
          </Show>
        </Show>
      </Show>
    </section>
  );
}

function Stop(props: { d: Delivery; onDone: () => void }) {
  const [mode, setMode] = createSignal<"idle" | "confirm" | "fail">("idle");
  const [code, setCode] = createSignal("");
  const [who, setWho] = createSignal("");
  const [reason, setReason] = createSignal(REASONS[0]!);
  const [other, setOther] = createSignal("");
  const [err, setErr] = createSignal<unknown>(null);
  const [busy, setBusy] = createSignal(false);
  const [ok, setOk] = createSignal(false);
  const map = () => `https://www.openstreetmap.org/search?query=${encodeURIComponent(`${addr(props.d)} ${props.d.country_code ?? ""}`)}`;

  async function confirm(e: SubmitEvent) {
    e.preventDefault();
    if (!/^\d{4}$/.test(code())) { setErr(new ApiProblem(422, "CODE_FORMAT", "Le code fait 4 chiffres.")); return; }
    setBusy(true); setErr(null);
    try {
      await need(ordersApi.POST("/deliveries/{delivery_id}/confirm", { params: { path: { delivery_id: props.d.delivery_id } },
        body: { code: code(), recipient_name: who().trim() || null } }));
      setOk(true); setTimeout(props.onDone, 1200);
    } catch (x) {
      setErr(x); setCode("");
      if (x instanceof ApiProblem && x.status === 423) setTimeout(props.onDone, 2500);   // verrouillée : elle quitte la liste
    } finally { setBusy(false); }
  }
  async function fail(e: SubmitEvent) {
    e.preventDefault();
    const r = reason() === "Autre" ? other().trim() : reason();
    if (r.length < 3) { setErr(new ApiProblem(422, "REASON", "Précisez le motif.")); return; }
    setBusy(true); setErr(null);
    try {
      await need(ordersApi.POST("/deliveries/{delivery_id}/fail", { params: { path: { delivery_id: props.d.delivery_id } }, body: { reason: r } }));
      props.onDone();
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }

  return (
    <article class={`card stop ${ok() ? "done" : ""}`}>
      <header><b>{props.d.order_ref}</b><small class="muted">confiée {ago(props.d.assigned_at)}</small></header>
      <p class="stop-who">{props.d.customer_name}<Show when={props.d.items}> · {props.d.items} article{props.d.items! > 1 ? "s" : ""}</Show></p>
      <p class="stop-addr">{addr(props.d) || "Adresse non renseignée : appelez le client"}</p>
      <div class="stop-links">
        <Show when={addr(props.d)}><a href={map()} target="_blank" rel="noopener noreferrer" class="small-link">Itinéraire</a></Show>
        <Show when={props.d.customer_phone}><a href={`tel:${props.d.customer_phone}`} class="small-link">Appeler {props.d.customer_phone}</a></Show>
      </div>
      <Show when={ok()}><p class="ok big">✓ Livraison validée</p></Show>
      <Show when={!ok()}>
        <Show when={mode() === "idle"}>
          <div class="stop-actions">
            <button onClick={() => { setMode("confirm"); setErr(null); }}>Valider la livraison</button>
            <button class="ghost" onClick={() => { setMode("fail"); setErr(null); }}>Impossible de livrer</button>
          </div>
        </Show>
        <Show when={mode() === "confirm"}>
          <form class="form stop-form" onSubmit={confirm}>
            <label>Code donné par le client
              <input class="code-input" inputmode="numeric" autocomplete="one-time-code" maxLength={4} placeholder="••••" required
                value={code()} onInput={(e) => { const v = e.currentTarget.value.replace(/\D/g, "").slice(0, 4); e.currentTarget.value = v; setCode(v); }}
                ref={(el) => setTimeout(() => el.focus())} aria-describedby={`hint-${props.d.delivery_id}`} />
            </label>
            <small id={`hint-${props.d.delivery_id}`} class="muted">Le client le trouve dans son suivi de commande. Ne remettez pas le colis sans ce code.</small>
            <label>Remis à (facultatif)<input value={who()} maxLength={80} placeholder="ex. le client, un voisin…" onInput={(e) => setWho(e.currentTarget.value)} /></label>
            <Show when={err()}><ErrorState compact error={err()} /></Show>
            <div class="stop-actions"><button disabled={busy() || code().length !== 4}>{busy() ? "Vérification…" : "Confirmer la remise"}</button>
              <button type="button" class="ghost" onClick={() => { setMode("idle"); setCode(""); setErr(null); }}>Annuler</button></div>
          </form>
        </Show>
        <Show when={mode() === "fail"}>
          <form class="form stop-form" onSubmit={fail}>
            <label>Motif<select value={reason()} onChange={(e) => setReason(e.currentTarget.value)}>
              <For each={[...REASONS, "Autre"]}>{(r) => <option>{r}</option>}</For></select></label>
            <Show when={reason() === "Autre"}><label>Précisez<input value={other()} maxLength={300} required onInput={(e) => setOther(e.currentTarget.value)} /></label></Show>
            <Show when={err()}><ErrorState compact error={err()} /></Show>
            <div class="stop-actions"><button class="danger" disabled={busy()}>{busy() ? "Envoi…" : "Signaler l'échec"}</button>
              <button type="button" class="ghost" onClick={() => { setMode("idle"); setErr(null); }}>Annuler</button></div>
          </form>
        </Show>
      </Show>
    </article>
  );
}
