/*
 * Onglet « Vue d'ensemble » (route / ; admin, catalog_manager, analyst, logistics) : le tableau de bord du jour.
 * KPI : GET /v1/dashboard/summary (CA, commandes payées, panier moyen, refus, taux de rupture, fraîcheur, `previous`
 * = hier à la même heure) ; courbes : GET /v1/dashboard/orders-hourly?day_offset=0 et 1 (fenêtres Spark, schéma analytics).
 * Stock critique : GET /v1/inventory/low-stock ; noms des produits : GraphQL products(first: 100).
 * Selon le rôle : dernières commandes (GET /v1/orders, limit 7) et entrepôts (fill-rate) pour admin, analyst, logistics ;
 * santé des services (GET /v1/platform/health) pour admin.
 * « À traiter » : compteurs de lib/todo.ts ; journal des alertes : flux SSE partagé de lib/alerts.ts, filtrable par gravité.
 * Sections titrées : Ventes du jour, Activité et priorités, Alertes temps réel, Opérations, Plateforme (admin) ;
 * chaque KPI et carte porte une aide « i » (Hint) ; loaders (pending, SkeletonList, Empty) au premier chargement seulement.
 * Tout l'écran est rechargé toutes les 15 s (et par le bouton Actualiser).
 */
import { A } from "@solidjs/router";
import { createMemo, createResource, createSignal, For, type JSX, onCleanup, onMount, Show } from "solid-js";
import { dashboardApi, gql, inventoryApi, ordersApi } from "../api/client";
import { Freshness } from "../components/Freshness";
import { RoleGuard } from "../components/RoleGuard";
import { hasRole } from "../lib/auth";
import { liveAlerts } from "../lib/alerts";
import { todo } from "../lib/todo";
import { Empty, Hint, pending, SkeletonList } from "../components/Loader";
import { ago, ALERT_TYPE, count, euros, int, ORDER_STATUS, pct, SEVERITY } from "../lib/format";

type Hour = { hour: string; orders: number; revenue_cents: number; payment_failures: number };
type Health = { service: string; language: string | null; status: "ok" | "degraded" };
type Fill = { warehouse_id: string; units: number; capacity: number; fill_pct: number; status: string };
type Order = { order_ref: string; customer_name: string; total_cents: number; created_at: string; status: string };
type Totals = { orders_count: number; revenue_cents: number; avg_basket_cents: number; payment_failures: number };

const NAMES = `query { products(first: 100) { edges { node { productId name brand } } } }`;
const LEVELS = ["critical", "warning", "info"] as const;
const HOURS = Array.from({ length: 24 }, (_, h) => h);

/** 24 valeurs (0 h à 23 h) à partir des lignes horaires de l'API. */
const perHour = (rows: Hour[] | undefined, pick: (r: Hour) => number) => {
  const m = new Map((rows ?? []).map((r) => [new Date(r.hour).getHours(), pick(r)]));
  return HOURS.map((h) => m.get(h) ?? 0);
};
/** Graduation « ronde » au-dessus du maximum (1, 2, 2,5 ou 5 × 10^n). */
const niceMax = (v: number) => {
  if (v <= 4) return 4;
  const p = 10 ** Math.floor(Math.log10(v));
  return ([1, 2, 2.5, 5, 10].find((s) => s * p >= v) ?? 10) * p;
};

/** Écart en % avec hier à la même heure ; invert = une hausse est une mauvaise nouvelle (refus). */
function Delta(props: { now: number; before: number | undefined; invert?: boolean }) {
  const d = () => (props.before ? (100 * (props.now - props.before)) / props.before : null);
  const tone = () => (d() == null || Math.abs(d()!) < 0.5 ? "flat" : (d()! > 0) !== !!props.invert ? "up" : "down");
  return (
    <span class={`delta ${tone()}`} title="par rapport à hier à la même heure">
      {d() == null ? "—" : `${d()! > 0 ? "↗ +" : d()! < 0 ? "↘ " : ""}${pct(Math.round(d()! * 10) / 10)}`}
    </span>
  );
}

function Spark(props: { values: number[]; upTo: number; tone?: string }) {
  const pts = () => {
    const v = props.values.slice(0, props.upTo + 1), max = Math.max(1, ...v);
    return v.map((x, i) => `${(300 * i) / 23},${44 - (40 * x) / max}`).join(" ");
  };
  return (
    <svg class={`spark-mini ${props.tone ?? ""}`} viewBox="0 0 300 48" preserveAspectRatio="none" aria-hidden="true">
      <line x1="0" y1="46" x2="300" y2="46" />
      <polyline points={`0,46 ${pts()} ${(300 * props.upTo) / 23},46`} class="area" />
      <polyline points={pts()} class="stroke" />
    </svg>
  );
}

function Kpi(props: { label: string; help: string; loading?: boolean; value: string; delta: JSX.Element; sub: JSX.Element; spark?: JSX.Element }) {
  return (
    <article class="card kpi-card" aria-busy={props.loading}>
      <h3>{props.label} <Hint text={props.help} /></h3>
      <Show when={!props.loading} fallback={<span class="skeleton" style={{ width: "60%", height: "34px", "border-radius": "10px" }} />}>
        <div class="kpi-value"><b>{props.value}</b>{props.delta}</div>
      </Show>
      <p class="kpi-sub">{props.sub}</p>
      {props.spark}
    </article>
  );
}

/** Onglet 1 : chiffres du jour (Spark) comparés à hier, activité horaire, files « À traiter », alertes, stocks, entrepôts, santé. */
export default function Overview() {
  const ops = hasRole("admin", "analyst", "logistics");
  const { counts, refetch: refetchTodo } = todo();
  const [summary, { refetch: r1 }] = createResource(async () =>
    (await dashboardApi.GET("/dashboard/summary")).data as unknown as Totals & { stockout_rate: number; data_freshness_seconds: number | null; previous?: Totals });
  const hourly = (offset: number) => async () =>
    ((await dashboardApi.GET("/dashboard/orders-hourly", { params: { query: { day_offset: offset } as never } })).data ?? []) as unknown as Hour[];
  const [today, { refetch: r2 }] = createResource(hourly(0));
  const [yesterday] = createResource(hourly(1));
  const [lowStock, { refetch: r3 }] = createResource(async () => (await inventoryApi.GET("/inventory/low-stock")).data ?? []);
  const [orders, { refetch: r4 }] = createResource(() => ops || null, async () =>
    ((await ordersApi.GET("/orders", { params: { query: { limit: 7 } } })).data?.items ?? []) as unknown as Order[]);
  const [fill, { refetch: r5 }] = createResource(() => ops || null, async () =>
    ((await dashboardApi.GET("/logistics/warehouses/fill-rate")).data ?? []) as unknown as Fill[]);
  const [health, { refetch: r6 }] = createResource(() => hasRole("admin") || null, async () =>
    ((await dashboardApi.GET("/platform/health")).data ?? []) as unknown as Health[]);
  const [names] = createResource(async () => {
    const d = await gql<{ products: { edges: { node: { productId: string; name: string; brand: string } }[] } }>(NAMES, {});
    return new Map(d.products.edges.map(({ node }) => [node.productId, `${node.brand} ${node.name}`]));
  });

  const { alerts } = liveAlerts();   // flux partagé (son et notification dans l'en-tête)
  const [level, setLevel] = createSignal("");
  const [now, setNow] = createSignal(Date.now());
  const [updated, setUpdated] = createSignal(new Date());
  const refreshAll = () => { r1(); r2(); r3(); if (ops) { r4(); r5(); } if (hasRole("admin")) r6(); refetchTodo(); setUpdated(new Date()); };
  onMount(() => {
    const t = setInterval(refreshAll, 15_000);
    const tick = setInterval(() => setNow(Date.now()), 5_000);
    onCleanup(() => { clearInterval(t); clearInterval(tick); });
  });

  const hourNow = () => new Date(now()).getHours();
  const label = (id: string) => names()?.get(id) ?? id;
  const shown = () => alerts().filter((a) => !level() || a.severity === level()).slice(0, 10);
  const prev = () => summary()?.previous;
  const series = createMemo(() => ({
    orders: perHour(today(), (r) => r.orders), revenue: perHour(today(), (r) => r.revenue_cents),
    failures: perHour(today(), (r) => r.payment_failures), before: perHour(yesterday(), (r) => r.orders),
  }));
  const refusal = () => { const s = summary(); const tot = (s?.orders_count ?? 0) + (s?.payment_failures ?? 0); return tot ? (100 * (s?.payment_failures ?? 0)) / tot : 0; };

  // Graphique principal : 24 h, aujourd'hui (plein) contre hier (pointillés), axe Y gradué
  const W = 760, H = 260, L = 44, B = 28, T = 12;
  const chart = createMemo(() => {
    const { orders: o, before: y } = series();
    const top = niceMax(Math.max(...o, ...y));
    const x = (h: number) => L + ((W - L - 8) * h) / 23;
    const yy = (v: number) => T + (H - T - B) * (1 - v / top);
    const line = (vals: number[]) => vals.map((v, h) => `${x(h).toFixed(1)},${yy(v).toFixed(1)}`).join(" ");
    const upTo = o.slice(0, hourNow() + 1);
    return { top, x, yy, today: line(upTo), area: `${x(0)},${yy(0)} ${line(upTo)} ${x(upTo.length - 1)},${yy(0)}`, yesterday: line(y),
      ticks: [0, 0.25, 0.5, 0.75, 1].map((f) => f * top), totalToday: o.reduce((a, b) => a + b, 0),
      totalBefore: y.slice(0, hourNow() + 1).reduce((a, b) => a + b, 0) };
  });

  const todoRows = () => {
    const c = counts();
    const rows: { label: string; help: string; n: number; more?: boolean; tone: string; icon: string; href?: string; act?: () => void; show: boolean }[] = [
      { label: "Alertes critiques (1 h)", help: "Alertes critiques de la dernière heure : affiche le journal filtré.", n: c?.critical ?? 0, tone: "bad", icon: "M12 3 2 20h20zM12 9v5M12 17h.01", act: () => { setLevel("critical"); document.getElementById("journal")?.scrollIntoView({ behavior: "smooth" }); }, show: true },
      { label: "Paiements refusés aujourd'hui", help: "Commandes en échec de paiement depuis minuit.", n: c?.failedPayments ?? 0, more: c?.failedPaymentsMore, tone: "bad", icon: "M3 7h18v10H3zM3 11h18M7 15h3", href: "/commandes", show: ops },
      { label: "Commandes en attente", help: "Commandes créées dont la Saga n'est pas encore terminée.", n: c?.pendingOrders ?? 0, more: c?.pendingOrdersMore, tone: "warn", icon: "M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", href: "/commandes", show: ops },
      { label: "Produits sous le seuil", help: "Produits à réapprovisionner.", n: c?.lowStock ?? 0, tone: "warn", icon: "M4 7l8-4 8 4v10l-8 4-8-4zM4 7l8 4 8-4M12 11v10", href: ops ? "/logistique" : undefined, show: true },
      { label: "Entrepôts proches de saturation", help: "Entrepôts remplis à plus de 90 %.", n: c?.saturated ?? 0, tone: "warn", icon: "M3 21V9l9-6 9 6v12M8 21v-6h8v6", href: "/logistique", show: ops },
      { label: "Services dégradés", help: "Services en panne ou ralentis selon Prometheus.", n: c?.degraded ?? 0, tone: "warn", icon: "M3 12h4l3-7 4 14 3-7h4", href: "/observabilite", show: hasRole("admin") },
    ];
    return rows.filter((r) => r.show);
  };
  const todoTotal = () => todoRows().reduce((a, r) => a + r.n, 0);

  return (
    <section class="overview">
      <header class="pagehead">
        <div>
          <h2>Vue d'ensemble</h2>
          <p>Ce qui se passe dans la boutique aujourd'hui : les ventes, ce qui demande une action, et l'état de chaque module.</p>
          <span class="updated">Mis à jour à {updated().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })} · <Freshness seconds={summary()?.data_freshness_seconds} />
            <Hint text="Les indicateurs sont calculés par Spark Structured Streaming à la minute, mis à jour toutes les 10 s et corrigés pendant 10 minutes (tolérance accordée aux événements tardifs)." below /></span>
        </div>
        <div class="pageactions">
          <span class="period" data-tip="Chaque chiffre est comparé à hier, à la même heure de la journée">Aujourd'hui <small>vs hier à la même heure</small></span>
          <button class="icon" onClick={refreshAll} aria-label="Actualiser" data-tip="Actualiser maintenant (sinon toutes les 15 s)">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5" /></svg>
          </button>
        </div>
      </header>

      <h3 class="section-title">Ventes du jour</h3>
      <div class="kpis4">
        <Kpi label="Chiffre d'affaires" help="Somme des commandes payées depuis minuit (TTC)." loading={pending(summary)} value={euros(summary()?.revenue_cents)}
          delta={<Delta now={summary()?.revenue_cents ?? 0} before={prev()?.revenue_cents} />}
          sub={<>vs hier · {euros(prev()?.revenue_cents)} à la même heure</>}
          spark={<Spark values={series().revenue} upTo={hourNow()} />} />
        <Kpi label="Commandes payées" help="Commandes dont le paiement a été accepté par la Saga aujourd'hui." loading={pending(summary)} value={int(summary()?.orders_count)}
          delta={<Delta now={summary()?.orders_count ?? 0} before={prev()?.orders_count} />}
          sub={<>vs hier · {int(prev()?.orders_count)} à la même heure</>}
          spark={<Spark values={series().orders} upTo={hourNow()} />} />
        <Kpi label="Panier moyen" help="Chiffre d'affaires divisé par le nombre de commandes payées. Le taux de rupture est la part des produits à 0 en stock." loading={pending(summary)} value={euros(summary()?.avg_basket_cents)}
          delta={<Delta now={summary()?.avg_basket_cents ?? 0} before={prev()?.avg_basket_cents} />}
          sub={<>vs hier · taux de rupture {pct(100 * (summary()?.stockout_rate ?? 0))}</>} />
        <Kpi label="Paiements refusés" help="Tentatives de paiement refusées aujourd'hui. Une hausse est une mauvaise nouvelle (fraude possible)." loading={pending(summary)} value={int(summary()?.payment_failures)}
          delta={<Delta now={summary()?.payment_failures ?? 0} before={prev()?.payment_failures} invert />}
          sub={<>{pct(Math.round(refusal() * 10) / 10)} des tentatives aujourd'hui</>}
          spark={<Spark values={series().failures} upTo={hourNow()} tone="bad" />} />
      </div>

      <h3 class="section-title">Activité et priorités</h3>
      <div class="bento">
        <article class="card span2">
          <h3>Commandes par heure <Hint text="Trait plein : aujourd'hui jusqu'à l'heure actuelle. Pointillés : hier sur toute la journée. Survolez une heure pour le détail." /></h3>
          <p class="cardsub">{int(chart().totalToday)} commandes aujourd'hui · {int(chart().totalBefore)} hier à la même heure</p>
          <div class="legend"><span class="today">Aujourd'hui</span><span class="before">Hier</span></div>
          <Show when={!pending(today)} fallback={<SkeletonList groups={2} />}>
            <div class="chart">
              <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Commandes par heure : ${chart().totalToday} aujourd'hui, ${chart().totalBefore} hier à la même heure`}>
                <For each={chart().ticks}>{(v) => <>
                  <line class="grid" x1={L} x2={W - 8} y1={chart().yy(v)} y2={chart().yy(v)} />
                  <text class="axis" x={L - 8} y={chart().yy(v) + 4} text-anchor="end">{int(Math.round(v))}</text>
                </>}</For>
                <For each={[0, 3, 6, 9, 12, 15, 18, 21]}>{(h) =>
                  <text class="axis" x={chart().x(h)} y={H - 8} text-anchor="middle">{h} h</text>}</For>
                <polyline class="before" points={chart().yesterday} />
                <polyline class="area" points={chart().area} />
                <polyline class="today" points={chart().today} />
                <circle class="dot" cx={chart().x(hourNow())} cy={chart().yy(series().orders[hourNow()] ?? 0)} r="5" />
                <For each={HOURS}>{(h) =>
                  <rect class="hit" x={chart().x(h) - 14} y={T} width="28" height={H - T - B}>
                    <title>{h} h : {series().orders[h]} commandes aujourd'hui, {series().before[h]} hier</title>
                  </rect>}</For>
              </svg>
            </div>
          </Show>
        </article>

        <article class="card todo">
          <h3>À traiter <Hint text="Ce qui demande une action maintenant. Cliquez une ligne pour ouvrir l'écran concerné." /></h3>
          <p class="cardsub">{count(todoTotal(), todoRows().some((r) => r.more))} élément{todoTotal() > 1 ? "s" : ""} en attente</p>
          <Show when={!pending(counts)} fallback={<SkeletonList groups={2} />}>
            <ul>
              <For each={todoRows()}>{(r) => {
                const body = <>
                  <span class="ico"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={r.icon} /></svg></span>
                  <span class="lbl">{r.label}</span>
                  <b class={`pill ${r.n > 0 ? r.tone : ""}`}>{count(r.n, r.more)}</b>
                  <span class="chev" aria-hidden="true">›</span>
                </>;
                return <li data-tip={r.help} class="tip-left">{r.href ? <A href={r.href}>{body}</A> : <button onClick={r.act}>{body}</button>}</li>;
              }}</For>
            </ul>
          </Show>
        </article>
      </div>

      <h3 class="section-title">Alertes temps réel</h3>
      <article class="card" id="journal">
        <h3>Journal des alertes <Hint text="Détectées par Spark : rupture de stock, pic de refus de paiement, pic de commandes, panier abandonné, entrepôt saturé et fraude par client (refus répétés, cartes multiples, rafale, montant anormal). Les critiques sont sonores." /></h3>
        <div class="chips small" role="group" aria-label="Filtrer par gravité">
          <button aria-pressed={!level()} onClick={() => setLevel("")}>Toutes</button>
          <For each={LEVELS}>{(l) => <button aria-pressed={level() === l} class={l} onClick={() => setLevel(l)}><span class="dot" />{SEVERITY[l]}</button>}</For>
        </div>
        <ul class="journal">
          <For each={shown()} fallback={<li class="empty">Aucune alerte{level() ? ` de niveau « ${SEVERITY[level()]} »` : ""} pour l'instant.</li>}>{(a) =>
            <li class={a.severity}>
              <span class="lvl">{SEVERITY[a.severity] ?? a.severity}</span>
              <span class="msg"><b>{ALERT_TYPE[a.alert_type] ?? a.alert_type}</b>{a.message}
                <Show when={a.alert_type === "low_stock"}><small>{label(a.subject_id)}</small></Show></span>
              <time title={new Date(a.detected_at).toLocaleString("fr-FR")}>{ago(a.detected_at, now())}</time>
            </li>}</For>
        </ul>
      </article>

      <h3 class="section-title">Opérations</h3>
      <div class="bento">
        <RoleGuard roles={["admin", "analyst", "logistics"]}>
          <article class="card">
            <h3>Dernières commandes <Hint text="Les 7 commandes les plus récentes, tous statuts confondus." /><A class="label" href="/commandes">tout voir</A></h3>
            <ul class="orders">
              <For each={orders() ?? []} fallback={<Empty as="li" loading={pending(orders)}>Aucune commande.</Empty>}>{(o) =>
                <li>
                  <span><b class="mono">{o.order_ref}</b><small>{o.customer_name} · {ago(o.created_at, now())}</small></span>
                  <span class="amount">{euros(o.total_cents)}<span class={`status ${o.status}`}>{ORDER_STATUS[o.status] ?? o.status}</span></span>
                </li>}</For>
            </ul>
          </article>
        </RoleGuard>

        <article class="card">
          <h3>Stock critique <Hint text="Produits dont le stock disponible est passé sous leur seuil de réapprovisionnement (service Stock)." /><span class="label">sous le seuil</span></h3>
          <ul class="stock">
            <For each={(lowStock() ?? []).slice(0, 5)} fallback={<Empty as="li" loading={pending(lowStock)}>Aucun produit sous son seuil.</Empty>}>{(s) =>
              <li>
                <span class={`count ${(s.available ?? 0) === 0 ? "low" : ""}`} data-tip="Pièces disponibles">{s.available ?? "-"}</span>
                <span><b>{label(s.product_id ?? "")}</b><small>{s.product_id} · {s.warehouse_id} · seuil {s.reorder_threshold}</small></span>
              </li>}</For>
          </ul>
        </article>

        <RoleGuard roles={["admin", "analyst", "logistics"]}>
          <article class="card">
            <h3>Entrepôts <Hint text="Taux de remplissage calculé par Spark. Au-delà de 90 %, l'entrepôt est signalé « saturation proche »." /><A class="label" href="/logistique">détail</A></h3>
            <ul class="fill">
              <For each={fill() ?? []} fallback={<Empty as="li" loading={pending(fill)}>Pas encore de mesure de remplissage.</Empty>}>{(w) =>
                <li class={w.status}>
                  <div><b class="mono">{w.warehouse_id}</b><span>{pct(w.fill_pct)}</span></div>
                  <div class="gauge"><div style={{ width: `${Math.min(100, w.fill_pct)}%` }} /></div>
                  <small>{int(w.units)} / {int(w.capacity)} unités{w.status === "saturation_proche" ? " · saturation proche" : ""}</small>
                </li>}</For>
            </ul>
          </article>
        </RoleGuard>
      </div>

      <RoleGuard roles={["admin"]}>
        <h3 class="section-title">Plateforme</h3>
        <article class="card">
          <h3>Santé des services <Hint text="État de chaque service vu par Prometheus. « Dégradé » : le service ne répond plus ou son disjoncteur est ouvert." />
            <span class="label">{(health() ?? []).filter((h) => h.status === "ok").length}/{(health() ?? []).length} OK</span></h3>
          <ul class="services">
            <For each={health() ?? []} fallback={<Empty as="li" loading={pending(health)}>Prometheus ne répond pas (profil obs arrêté ?).</Empty>}>{(h) =>
              <li class={h.status}><span class="dot" /><span>{h.service}</span><small>{h.language ?? "infra"}</small></li>}</For>
          </ul>
        </article>
      </RoleGuard>
    </section>
  );
}
