/*
 * Onglet « Commandes » (route /commandes ; admin, analyst, logistics) : liste, filtres et changement de statut.
 * Lecture : GET /v1/orders (limit 100, status selon le filtre, from = minuit il y a 0, 7 ou 30 jours selon la période).
 * Écriture (admin, logistics) : PATCH /v1/orders/{order_id}/status {to_status, reason} ; transitions proposées (NEXT) :
 * paid -> preparing | cancelled, preparing -> cancelled ; motif obligatoire pour annuler. Expédition : onglet Livraisons
 * (commande confiée à un livreur) ; livraison : validée par le livreur seul, avec le code du client.
 * Les statuts pending, paid et payment_failed sont posés par la Saga du service Orders, pas par cet écran.
 * Recherche, tri et pagination côté navigateur (DataTable) ; erreurs de l'API affichées via apiError().
 * Export CSV des lignes filtrées (bouton « Exporter », fichier commandes-AAAA-MM-JJ.csv) ; aides « i » (Hint, help).
 */
import { createResource, createSignal, Show } from "solid-js";
import { apiError, ordersApi } from "../api/client";
import { DataTable, ICON, IconAction, Person, Pill, Select } from "../components/DataTable";
import { hasRole } from "../lib/auth";
import { ago, euros, ORDER_STATUS as LABELS } from "../lib/format";
import { Hint } from "../components/Loader";

type Order = { order_id: string; order_ref: string; customer_name: string; status: string; total_cents: number; created_at: string };

const TONE: Record<string, "ok" | "warn" | "bad" | "info" | "muted"> = {
  paid: "ok", delivered: "ok", preparing: "info", shipped: "info", pending: "warn", payment_failed: "bad", cancelled: "muted" };
// Transitions manuelles autorisées par l'API (PATCH /v1/orders/{id}/status) : le reste est fait par la Saga
const NEXT: Record<string, { to: string; label: string; icon: string; danger?: boolean }[]> = {
  paid: [{ to: "preparing", label: "Passer en préparation", icon: ICON.box }, { to: "cancelled", label: "Annuler la commande", icon: ICON.cancel, danger: true }],
  // Expédier = confier à un livreur (onglet Livraisons) ; « livrée » n'est posée que par le livreur (code du client)
  preparing: [{ to: "cancelled", label: "Annuler la commande", icon: ICON.cancel, danger: true }],
};
const since = (days: number) => { const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() - days); return d.toISOString(); };

/** Onglet 2 : commandes (service Commandes, Python) : filtres, recherche, tri, changement de statut. */
export default function Orders() {
  const [status, setStatus] = createSignal("");
  const [period, setPeriod] = createSignal("0");
  const [msg, setMsg] = createSignal<{ ok: boolean; text: string } | null>(null);
  const [orders, { refetch }] = createResource(() => ({ s: status(), p: period() }), async ({ s, p }) =>
    ((await ordersApi.GET("/orders", { params: { query: { limit: 100, ...(s ? { status: s as never } : {}), from: since(Number(p)) } as never } })).data?.items ?? []) as unknown as Order[]);
  const canChange = hasRole("admin", "logistics");

  async function change(o: Order, to: string) {
    let reason: string | undefined;
    if (to === "cancelled") {
      reason = window.prompt(`Motif de l'annulation de ${o.order_ref} (obligatoire) :`)?.trim();
      if (!reason) return;
    }
    const r = await ordersApi.PATCH("/orders/{order_id}/status", { params: { path: { order_id: o.order_id } }, body: { to_status: to as never, ...(reason ? { reason } : {}) } });
    setMsg(r.error ? { ok: false, text: apiError(r.error) } : { ok: true, text: `${o.order_ref} : ${LABELS[to] ?? to}` });
    refetch();
    setTimeout(() => setMsg(null), 5000);
  }

  return (
    <section>
      <header class="pagehead">
        <div>
          <h2>Commandes <Hint text="Toutes les commandes du site. Utilisez les icônes de fin de ligne pour faire avancer la préparation et l'expédition." below /></h2>
          <p>Les commandes du site et leur statut. La Saga gère le paiement ; la logistique fait avancer la préparation et l'expédition.</p>
        </div>
      </header>
      <Show when={msg()}>{(m) => <p class={m().ok ? "notice" : "error"} role="status">{m().text}</p>}</Show>
      <DataTable
        rows={orders()}
        loading={orders.loading}
        rowKey={(o) => o.order_id}
        searchText={(o) => `${o.order_ref} ${o.customer_name}`}
        searchPlaceholder="Référence ou nom du client…"
        defaultSort={{ key: "date", dir: "desc" }}
        empty="Aucune commande pour ces filtres."
        exportName="commandes"
        filters={<>
          <Select label="Statut" value={status()} onChange={setStatus}
            options={[["", "Tous les statuts"], ...Object.entries(LABELS).map(([k, v]) => [k, v[0]!.toUpperCase() + v.slice(1)] as [string, string])]} />
          <Select label="Période" value={period()} onChange={setPeriod}
            options={[["0", "Aujourd'hui"], ["7", "7 derniers jours"], ["30", "30 derniers jours"]]} />
        </>}
        columns={[
          { key: "client", label: "Client", help: "Nom du client et référence de la commande.", csv: (o) => `${o.customer_name} (${o.order_ref})`, sort: (a, b) => a.customer_name.localeCompare(b.customer_name),
            render: (o) => <Person name={o.customer_name} sub={<span class="mono">{o.order_ref}</span>} /> },
          { key: "status", label: "Statut", help: "Avancement : en attente → payée → en préparation → expédiée → livrée. La Saga gère le paiement.", csv: (o) => LABELS[o.status] ?? o.status,
            sort: (a, b) => a.status.localeCompare(b.status),
            render: (o) => <Pill tone={TONE[o.status] ?? "muted"}>{LABELS[o.status] ?? o.status}</Pill> },
          { key: "date", label: "Date", help: "Date et heure de création de la commande.", csv: (o) => new Date(o.created_at).toLocaleString("fr-FR"), sort: (a, b) => a.created_at.localeCompare(b.created_at),
            render: (o) => <span class="cell2"><b>{new Date(o.created_at).toLocaleDateString("fr-FR")}</b><small>{new Date(o.created_at).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })} · {ago(o.created_at)}</small></span> },
          { key: "total", label: "Montant", align: "right", help: "Total TTC de la commande.", csv: (o) => (o.total_cents / 100).toFixed(2).replace(".", ","), sort: (a, b) => a.total_cents - b.total_cents,
            render: (o) => <b class="amount-cell">{euros(o.total_cents)}</b> },
        ]}
        actions={canChange ? (o) => <>{(NEXT[o.status] ?? []).map((n) => <IconAction icon={n.icon} label={n.label} danger={n.danger} onClick={() => change(o, n.to)} />)}</> : undefined}
      />
    </section>
  );
}
