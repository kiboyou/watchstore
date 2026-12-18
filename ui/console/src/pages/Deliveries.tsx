/*
 * Onglet « Livraisons » (route /livraisons ; admin et logistics en écriture, analyst en lecture) : la logistique confie
 * les commandes aux livreurs et suit les tournées. C'est le livreur, et lui seul, qui valide la livraison (code client).
 * Blocs : « À confier » (commandes paid / preparing sans livreur, et livraisons en échec ou verrouillées à réattribuer),
 *   « En cours » (livreur, depuis quand, essais de code), « Livreurs » (livraisons en cours et du jour, activation),
 *   formulaire « Nouveau livreur » : compte Auth (POST /v1/admin/users, rôle courier) puis profil
 *   (POST /v1/couriers) ; « Terminées » (dernières livraisons livrées).
 * API : GET /v1/orders?status=paid|preparing, GET/POST /v1/deliveries, GET/POST/PATCH /v1/couriers (Orders),
 *   POST /v1/admin/users (Auth). Erreurs : ErrorState (chargement, avec Réessayer) et bandeau par action.
 * Rafraîchi toutes les 15 s.
 */
import { createMemo, createResource, createSignal, For, onCleanup, onMount, Show } from "solid-js";
import { authApi, need, ordersApi } from "../api/client";
import { ErrorState } from "../components/ErrorState";
import { Empty, Hint, Loading } from "../components/Loader";
import { hasRole } from "../lib/auth";
import { ago, euros } from "../lib/format";

type Courier = { courier_id: string; name: string; phone: string | null; zone: string | null; active: boolean; open_deliveries: number; delivered_today: number };
type Delivery = { delivery_id: string; order_id: string; order_ref: string; courier_id: string; courier_name: string | null; status: string;
  attempts: number; assigned_at: string; closed_at: string | null; recipient_name: string | null; note: string | null; customer_name: string | null;
  ship_address: string | null; ship_postal_code: string | null; ship_city: string | null; items: number | null };
type OrderRow = { order_id: string; order_ref: string; customer_name: string; status: string; total_cents: number; created_at: string };

const STATUS: Record<string, string> = { assigned: "En cours", delivered: "Livrée", failed: "Échec", locked: "Verrouillée (5 codes faux)" };
const addr = (d: Delivery) => [d.ship_address, [d.ship_postal_code, d.ship_city].filter(Boolean).join(" ")].filter(Boolean).join(", ") || "Adresse non renseignée";

export default function Deliveries() {
  const canEdit = hasRole("admin", "logistics");
  const [data, { refetch }] = createResource(async () => {
    const [couriers, deliveries, paid, preparing] = await Promise.all([
      canEdit ? need(ordersApi.GET("/couriers", {})) as Promise<unknown> as Promise<Courier[]> : Promise.resolve([] as Courier[]),
      need(ordersApi.GET("/deliveries", { params: { query: { limit: 200 } } })) as Promise<unknown> as Promise<Delivery[]>,
      need(ordersApi.GET("/orders", { params: { query: { status: "paid", limit: 100 } as never } })) as Promise<unknown> as Promise<{ items: OrderRow[] }>,
      need(ordersApi.GET("/orders", { params: { query: { status: "preparing", limit: 100 } as never } })) as Promise<unknown> as Promise<{ items: OrderRow[] }>,
    ]);
    return { couriers, deliveries, toShip: [...preparing.items, ...paid.items] };
  });
  onMount(() => { const t = setInterval(() => { if (!data.error) refetch(); }, 15_000); onCleanup(() => clearInterval(t)); });

  const [actionErr, setActionErr] = createSignal<unknown>(null);
  const [busy, setBusy] = createSignal<string | null>(null);
  const [pick, setPick] = createSignal<Record<string, string>>({});
  const active = createMemo(() => (data()?.couriers ?? []).filter((c) => c.active));
  // Dernière livraison de chaque commande : une commande en échec n'est à réattribuer que si rien n'a repris depuis
  const latest = createMemo(() => {
    const m = new Map<string, Delivery>();
    for (const d of data()?.deliveries ?? []) if (!m.has(d.order_id)) m.set(d.order_id, d);
    return [...m.values()];
  });
  const toRetry = () => latest().filter((d) => d.status === "failed" || d.status === "locked");
  const open = () => (data()?.deliveries ?? []).filter((d) => d.status === "assigned");
  const done = () => (data()?.deliveries ?? []).filter((d) => d.status === "delivered").slice(0, 15);

  async function assign(orderId: string) {
    const courier = pick()[orderId] ?? active()[0]?.courier_id;
    if (!courier) { setActionErr(new Error("Aucun livreur actif : ajoutez-en un ci-dessous.")); return; }
    setBusy(orderId); setActionErr(null);
    try { await need(ordersApi.POST("/deliveries", { body: { order_id: orderId, courier_id: courier } })); refetch(); }
    catch (e) { setActionErr(e); } finally { setBusy(null); }
  }
  async function toggle(c: Courier) {
    setActionErr(null);
    try { await need(ordersApi.PATCH("/couriers/{courier_id}", { params: { path: { courier_id: c.courier_id } }, body: { active: !c.active } })); refetch(); }
    catch (e) { setActionErr(e); }
  }

  const Picker = (p: { orderId: string }) => (
    <select aria-label="Livreur" value={pick()[p.orderId] ?? active()[0]?.courier_id ?? ""} onChange={(e) => setPick({ ...pick(), [p.orderId]: e.currentTarget.value })}>
      <For each={active()} fallback={<option value="">Aucun livreur actif</option>}>{(c) =>
        <option value={c.courier_id}>{c.name}{c.zone ? ` · ${c.zone}` : ""} ({c.open_deliveries} en cours)</option>}</For>
    </select>
  );

  return (
    <section class="deliveries">
      <h2>Livraisons <Hint text="Confiez chaque commande à un livreur : elle passe « expédiée ». Le livreur la valide avec le code à 4 chiffres que le client voit dans son suivi : elle passe « livrée ». Personne d'autre ne peut la marquer livrée." below /></h2>
      <Show when={actionErr()}><ErrorState compact error={actionErr()} /></Show>
      <Show when={!data.error} fallback={<ErrorState error={data.error} title="Les livraisons ne se chargent pas" onRetry={refetch} />}>
        <Show when={data()} fallback={<Loading label="Chargement des livraisons" />}>
          <div class="grid-2">
            <div class="card">
              <h3>À confier <span class="pill warn">{(data()?.toShip.length ?? 0) + toRetry().length}</span></h3>
              <table class="table"><thead><tr><th>Commande</th><th>Client</th><th class="num">Montant</th><th>Livreur</th><th /></tr></thead>
                <tbody>
                  <For each={toRetry()}>{(d) =>
                    <tr class="row-warn"><td><b>{d.order_ref}</b><small class="block bad">{STATUS[d.status]} : {d.note ?? ""}</small></td>
                      <td>{d.customer_name}<small class="block muted">{addr(d)}</small></td><td class="num">—</td>
                      <td><Show when={canEdit}><Picker orderId={d.order_id} /></Show></td>
                      <td><Show when={canEdit}><button class="small" disabled={busy() === d.order_id} onClick={() => assign(d.order_id)}>Réattribuer</button></Show></td></tr>}</For>
                  <For each={data()!.toShip} fallback={<Show when={!toRetry().length}><tr><td colspan="5"><Empty loading={false}>Rien à expédier : toutes les commandes payées sont confiées.</Empty></td></tr></Show>}>{(o) =>
                    <tr><td><b>{o.order_ref}</b><small class="block muted">{o.status === "preparing" ? "En préparation" : "Payée"} · {ago(o.created_at)}</small></td>
                      <td>{o.customer_name}</td><td class="num">{euros(o.total_cents)}</td>
                      <td><Show when={canEdit}><Picker orderId={o.order_id} /></Show></td>
                      <td><Show when={canEdit}><button class="small" disabled={busy() === o.order_id} onClick={() => assign(o.order_id)}>{busy() === o.order_id ? "…" : "Confier"}</button></Show></td></tr>}</For>
                </tbody></table>
            </div>
            <div class="card">
              <h3>En cours <span class="pill">{open().length}</span></h3>
              <ul class="list">
                <For each={open()} fallback={<Empty loading={false} as="li">Aucune livraison en cours.</Empty>}>{(d) =>
                  <li><div><b>{d.order_ref}</b> · {d.customer_name}<small class="block muted">{addr(d)}</small></div>
                    <div class="right"><span class="pill-status">{d.courier_name}</span><small class="block muted">depuis {ago(d.assigned_at)}{d.attempts ? ` · ${d.attempts} code(s) faux` : ""}</small></div></li>}</For>
              </ul>
            </div>
          </div>
          <Show when={canEdit}><Couriers list={data()!.couriers} onToggle={toggle} onCreated={refetch} /></Show>
          <div class="card">
            <h3>Dernières livraisons validées</h3>
            <ul class="list">
              <For each={done()} fallback={<Empty loading={false} as="li">Aucune livraison validée pour l'instant.</Empty>}>{(d) =>
                <li><div><b>{d.order_ref}</b> · {d.customer_name}<small class="block muted">{addr(d)}</small></div>
                  <div class="right"><span class="ok">✓ {d.courier_name}</span><small class="block muted">{d.closed_at ? ago(d.closed_at) : ""}{d.recipient_name ? ` · remis à ${d.recipient_name}` : ""}</small></div></li>}</For>
            </ul>
          </div>
        </Show>
      </Show>
    </section>
  );
}

function Couriers(props: { list: Courier[]; onToggle: (c: Courier) => void; onCreated: () => void }) {
  const [open, setOpen] = createSignal(false);
  const [err, setErr] = createSignal<unknown>(null);
  const [busy, setBusy] = createSignal(false);
  const [done, setDone] = createSignal<string | null>(null);
  async function create(e: SubmitEvent) {
    e.preventDefault();
    const f = new FormData(e.currentTarget as HTMLFormElement);
    const v = (k: string) => String(f.get(k) ?? "").trim();
    setBusy(true); setErr(null); setDone(null);
    try {
      // 1. compte de connexion (Auth, rôle courier) ; 2. profil livreur (Orders)
      const u = await need(authApi.POST("/admin/users", { body: { email: v("email"), display_name: v("name"), password: v("password"), roles: ["courier"] } as never })) as unknown as { user_id: string };
      await need(ordersApi.POST("/couriers", { body: { courier_id: u.user_id, name: v("name"), phone: v("phone") || null, zone: v("zone") || null } }));
      setDone(`${v("name")} peut se connecter avec ${v("email")}.`);
      (e.currentTarget as HTMLFormElement).reset(); setOpen(false); props.onCreated();
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <div class="card">
      <h3>Livreurs <span class="pill">{props.list.filter((c) => c.active).length} actifs</span>
        <button class="small ghost label" onClick={() => setOpen(!open())}>{open() ? "Fermer" : "+ Nouveau livreur"}</button></h3>
      <Show when={done()}><p class="ok">{done()}</p></Show>
      <Show when={open()}>
        <form class="form inline-grid" onSubmit={create}>
          <label>Nom<input name="name" required maxLength={80} placeholder="Prénom Nom" /></label>
          <label>E-mail de connexion<input name="email" type="email" required placeholder="prenom.nom@watchstore.local" /></label>
          <label>Mot de passe<input name="password" type="password" required minLength={12} placeholder="12 caractères minimum" /></label>
          <label>Téléphone<input name="phone" type="tel" maxLength={30} /></label>
          <label>Zone<input name="zone" maxLength={80} placeholder="ex. Paris Est" /></label>
          <button disabled={busy()}>{busy() ? "Création…" : "Créer le livreur"}</button>
          <Show when={err()}><ErrorState compact error={err()} /></Show>
        </form>
      </Show>
      <table class="table"><thead><tr><th>Livreur</th><th>Zone</th><th class="num">En cours</th><th class="num">Livrées aujourd'hui</th><th>Statut</th></tr></thead>
        <tbody><For each={props.list} fallback={<tr><td colspan="5"><Empty loading={false}>Aucun livreur : créez-en un pour confier des commandes.</Empty></td></tr>}>{(c) =>
          <tr class={c.active ? "" : "muted"}><td><b>{c.name}</b><small class="block muted">{c.phone ?? ""}</small></td><td>{c.zone ?? "—"}</td>
            <td class="num">{c.open_deliveries}</td><td class="num">{c.delivered_today}</td>
            <td><button class="small ghost" onClick={() => props.onToggle(c)} title={c.active ? "Ne plus lui confier de livraison" : "Lui confier de nouveau des livraisons"}>{c.active ? "Actif · désactiver" : "Inactif · activer"}</button></td></tr>}</For></tbody></table>
    </div>
  );
}
