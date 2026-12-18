/*
 * Composant racine : routeur, garde d'authentification et coquille de la console.
 * Routes : / (Vue d'ensemble), /commandes, /catalogue, /logistique, /flux, /observabilite, /outils, /admin ;
 * toute autre route redirige vers /. Les pages sont chargées à la demande (lazy), sauf Login.
 * Layout : sans session (lib/auth.ts) affiche Login ; sinon Shell = barre latérale filtrée par rôle (SECTIONS) en
 * accordéon, repliable en rail d'icônes, tiroir sur mobile (bouton burger, Échap), pastilles « À traiter » (lib/todo.ts)
 * avec explication (badgeHelp) ; en-tête : fil d'Ariane, palette Ctrl/⌘ + K, horloge, son, ThemeButton (clair/sombre),
 * cloche de notifications (Bell : alertes non « info », non lues depuis la dernière ouverture), menu de compte,
 * barre de progression pendant le chargement d'une page (useIsRouting).
 * État d'interface mémorisé par stored() (lib/theme.ts) : watchstore.sidebar.rail, watchstore.sidebar.closed,
 * watchstore.alerts.seen.
 * Appels : GET /v1/auth/me (identité du menu de compte) ; alertes en direct de lib/alerts.ts (SSE) affichées en toast.
 * Règle : filtrer les onglets par rôle n'est qu'un confort (reflet de docs/security/rbac_matrix.md) : l'API répond 403.
 * Déconnexion : resetTodo() et resetAlerts() (coupe le flux SSE) puis logout().
 */
import { Router, Route, A, Navigate, useIsRouting, useLocation, useNavigate, type RouteSectionProps } from "@solidjs/router";
import { ErrorBoundary, For, type JSX, Show, createMemo, createResource, createSignal, lazy, onCleanup, onMount } from "solid-js";
import { authApi } from "./api/client";
import { liveAlerts, playAlert, resetAlerts } from "./lib/alerts";
import { session, logout, hasRole, courierOnly, type Role } from "./lib/auth";
import { PageCrash } from "./components/ErrorState";
import { ago, ALERT_TYPE, count, dateTime, SEVERITY } from "./lib/format";
import { Logo, ThemeButton } from "./components/Brand";
import { stored } from "./lib/theme";
import { resetTodo, todo } from "./lib/todo";
import Login from "./pages/Login";

const Overview = lazy(() => import("./pages/Overview"));
const Orders = lazy(() => import("./pages/Orders"));
const Catalog = lazy(() => import("./pages/Catalog"));
const Logistics = lazy(() => import("./pages/Logistics"));
const Observability = lazy(() => import("./pages/Observability"));
const Flow = lazy(() => import("./pages/Flow"));
const Tools = lazy(() => import("./pages/Tools"));
const Admin = lazy(() => import("./pages/Admin"));
const Deliveries = lazy(() => import("./pages/Deliveries"));
const Courier = lazy(() => import("./pages/Courier"));
const NotFound = () => (
  <section class="crash"><h2>Écran introuvable</h2><p class="muted">Cette adresse ne correspond à aucun onglet de la console.</p>
    <A href="/">Retour à l'accueil</A></section>
);

type Counts = NonNullable<ReturnType<ReturnType<typeof todo>["counts"]>>;
type Me = { sub: string; roles: string[]; email?: string; display_name?: string; created_at?: string; last_login_at?: string | null };

const svg = (d: string, size = 18) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={d} /></svg>
);
const icon = (d: string) => () => svg(d);
const ICONS = {
  overview: icon("M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z"),
  orders: icon("M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6"),
  catalog: icon("M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10zM12 10v2l1.5 1M9 7.5 9.7 3h4.6l.7 4.5M9 16.5l.7 4.5h4.6l.7-4.5"),
  logistics: icon("M3 6h11v10H3zM14 9h4l3 3v4h-7M7 18a2 2 0 1 0 0-.01M17 18a2 2 0 1 0 0-.01"),
  flow: icon("M4 6h4v4H4zM16 6h4v4h-4zM10 14h4v4h-4zM8 8h8M6 10v2a2 2 0 0 0 2 2h2M18 10v2a2 2 0 0 1-2 2h-2"),
  observability: icon("M3 12h4l3-7 4 14 3-7h4"),
  tools: icon("M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"),
  deliveries: icon("M3 7l9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4M12 11v10"),
  route: icon("M6 19a2 2 0 1 0 0-.01M18 7a2 2 0 1 0 0-.01M6 17V9a3 3 0 0 1 3-3h3M18 9v6a3 3 0 0 1-3 3h-3"),
  admin: icon("M16 19v-1a4 4 0 0 0-8 0v1M12 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM20 19v-1a3 3 0 0 0-2-2.8M17 5.2a3 3 0 0 1 0 5.6"),
};
const SOUND_ON = "M11 5 6 9H3v6h3l5 4zM15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13";
const SOUND_OFF = "M11 5 6 9H3v6h3l5 4zM22 9l-6 6M16 9l6 6";

// Sections et rôles : reflet de la matrice des droits (docs/security/rbac_matrix.md) ; badge = compteur « À traiter »
const SECTIONS: { title: string; tabs: { path: string; label: string; icon: () => JSX.Element; roles: Role[]; badge?: (c: Counts) => number; badgeMore?: (c: Counts) => boolean; tone?: string; badgeHelp?: string }[] }[] = [
  { title: "Pilotage", tabs: [
    { path: "/", label: "Vue d'ensemble", icon: ICONS.overview, roles: ["admin", "catalog_manager", "analyst", "logistics"], badge: (c) => c.critical, tone: "bad", badgeHelp: "Alertes critiques de la dernière heure" },
  ] },
  { title: "Ventes", tabs: [
    { path: "/commandes", label: "Commandes", icon: ICONS.orders, roles: ["admin", "analyst", "logistics"], badge: (c) => c.failedPayments, badgeMore: (c) => c.failedPaymentsMore, tone: "bad", badgeHelp: "Paiements refusés aujourd'hui" },
    { path: "/catalogue", label: "Catalogue", icon: ICONS.catalog, roles: ["admin", "catalog_manager", "analyst", "logistics"] },
  ] },
  { title: "Opérations", tabs: [
    { path: "/logistique", label: "Logistique", icon: ICONS.logistics, roles: ["admin", "analyst", "logistics"], badge: (c) => c.lowStock, tone: "warn", badgeHelp: "Produits sous leur seuil de réapprovisionnement" },
    { path: "/livraisons", label: "Livraisons", icon: ICONS.deliveries, roles: ["admin", "analyst", "logistics"] },
  ] },
  { title: "Tournée", tabs: [
    { path: "/mes-livraisons", label: "Mes livraisons", icon: ICONS.route, roles: ["courier"] },
  ] },
  { title: "Plateforme", tabs: [
    { path: "/flux", label: "Flux & orchestration", icon: ICONS.flow, roles: ["admin"] },
    { path: "/observabilite", label: "Observabilité", icon: ICONS.observability, roles: ["admin"], badge: (c) => c.degraded, tone: "warn", badgeHelp: "Services dégradés selon Prometheus" },
    { path: "/outils", label: "Outils", icon: ICONS.tools, roles: ["admin"] },
    { path: "/admin", label: "Comptes & accès", icon: ICONS.admin, roles: ["admin"] },
  ] },
];
const ROLE_LABELS: Record<string, string> = { admin: "Administrateur", catalog_manager: "Gestion du catalogue", analyst: "Analyste", logistics: "Logistique", courier: "Livreur", service_account: "Service" };
const initials = (s: string) => s.split(/[\s.@]+/).filter(Boolean).map((p) => p[0]).join("").slice(0, 2).toUpperCase();

function Clock() {
  const [now, setNow] = createSignal(new Date());
  const t = setInterval(() => setNow(new Date()), 1000);
  onCleanup(() => clearInterval(t));
  return <time>{now().toLocaleTimeString("fr-FR")}</time>;
}

/** Palette « Aller à… » : Ctrl/⌘ + K, flèches, Entrée. */
function Palette(props: { open: boolean; onClose: () => void; tabs: { path: string; label: string; section: string }[] }) {
  const navigate = useNavigate();
  const [q, setQ] = createSignal("");
  const [i, setI] = createSignal(0);
  const hits = createMemo(() => props.tabs.filter((t) => `${t.label} ${t.section}`.toLowerCase().includes(q().toLowerCase())));
  const go = (path: string) => { navigate(path); setQ(""); props.onClose(); };
  return (
    <Show when={props.open}>
      <div class="palette-backdrop" onClick={props.onClose}>
        <div class="palette" role="dialog" aria-modal="true" aria-label="Aller à" onClick={(e) => e.stopPropagation()}>
          <input ref={(el) => setTimeout(() => el.focus())} placeholder="Aller à…" value={q()} aria-label="Rechercher un écran"
            onInput={(e) => { setQ(e.currentTarget.value); setI(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setI((i() + 1) % Math.max(1, hits().length)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setI((i() - 1 + hits().length) % Math.max(1, hits().length)); }
              else if (e.key === "Enter" && hits()[i()]) go(hits()[i()]!.path);
              else if (e.key === "Escape") props.onClose();
            }} />
          <ul>
            <For each={hits()} fallback={<li class="empty">Aucun écran ne correspond.</li>}>{(t, k) =>
              <li><button class={k() === i() ? "on" : ""} onMouseEnter={() => setI(k())} onClick={() => go(t.path)}>
                {t.label}<small>{t.section}</small></button></li>}</For>
          </ul>
        </div>
      </div>
    </Show>
  );
}

/** Menu du compte connecté (en-tête) : identité, rôles, son des alertes, administration, déconnexion. */
function AccountMenu(props: { me: Me | undefined; onLogout: () => void }) {
  const [open, setOpen] = createSignal(false);
  const { muted, toggleMute } = liveAlerts();
  const name = () => props.me?.display_name ?? props.me?.email ?? ROLE_LABELS[session()!.roles[0]!] ?? "Compte";
  onMount(() => {
    const close = (e: MouseEvent) => { if (!(e.target as HTMLElement).closest(".account")) setOpen(false); };
    document.addEventListener("click", close);
    onCleanup(() => document.removeEventListener("click", close));
  });
  return (
    <div class="account anchor">
      <button class="account-btn" aria-expanded={open()} aria-haspopup="menu" onClick={() => setOpen(!open())}>
        <span class="avatar">{initials(name())}</span><span class="account-name">{name()}</span>{svg("m6 9 6 6 6-6", 16)}
      </button>
      <Show when={open()}>
        <div class="popover pad" role="menu">
          <div class="account-id"><span class="avatar big">{initials(name())}</span>
            <span><b>{name()}</b><small>{props.me?.email ?? props.me?.sub}</small></span></div>
          <div class="rolechips"><For each={props.me?.roles ?? session()!.roles}>{(r) => <span class="rolechip on">{ROLE_LABELS[r] ?? r}</span>}</For></div>
          <dl class="account-facts">
            <Show when={props.me?.last_login_at}><div><dt>Connecté</dt><dd title={dateTime(props.me!.last_login_at!)}>{ago(props.me!.last_login_at!)}</dd></div></Show>
            <Show when={props.me?.created_at}><div><dt>Compte créé</dt><dd>{new Date(props.me!.created_at!).toLocaleDateString("fr-FR")}</dd></div></Show>
          </dl>
          <button role="menuitem" class="menuitem" onClick={toggleMute}>{svg(muted() ? SOUND_OFF : SOUND_ON)}{muted() ? "Activer le son des alertes" : "Couper le son des alertes"}</button>
          <button role="menuitem" class="menuitem" onClick={() => playAlert("critical", true)}>{svg("M9 18V5l12-2v13M9 18a3 3 0 1 1-3-3 3 3 0 0 1 3 3zM21 16a3 3 0 1 1-3-3 3 3 0 0 1 3 3z")}Tester le son (alerte critique)</button>
          <Show when={hasRole("admin")}><A role="menuitem" class="menuitem" href="/admin" onClick={() => setOpen(false)}>{ICONS.admin()}Comptes & accès</A></Show>
          <button role="menuitem" class="menuitem danger-text" onClick={props.onLogout}>{svg("M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10")}Se déconnecter</button>
        </div>
      </Show>
    </div>
  );
}

/** Cloche : alertes temps réel (non lues = arrivées depuis la dernière ouverture), lien vers le journal. */
function Bell() {
  const { alerts } = liveAlerts();
  const [open, setOpen] = createSignal(false);
  const [seen, setSeen] = stored("watchstore.alerts.seen", 0);
  const time = (a: { detected_at: string }) => new Date(a.detected_at).getTime();
  const important = () => alerts().filter((a) => a.severity !== "info");
  const unread = () => important().filter((a) => time(a) > seen()).length;
  const close = () => { setSeen(Date.now()); setOpen(false); };
  onMount(() => {
    const outside = (e: MouseEvent) => { if (open() && !(e.target as HTMLElement).closest(".bell-wrap")) close(); };
    document.addEventListener("click", outside);
    onCleanup(() => document.removeEventListener("click", outside));
  });
  return (
    <div class="anchor bell-wrap">
      <button class="icon bell tip-below" onClick={() => (open() ? close() : setOpen(true))} aria-expanded={open()} aria-haspopup="dialog"
        aria-label={`Notifications${unread() ? ` : ${unread()} non lues` : ""}`} data-tip={open() ? undefined : "Alertes temps réel : rupture, fraude, entrepôts"}>
        {svg("M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10 20a2 2 0 0 0 4 0")}
        <Show when={unread()}><span class="count">{unread() > 99 ? "99+" : unread()}</span></Show>
      </button>
      <Show when={open()}>
        <div class="popover" role="dialog" aria-label="Notifications">
          <header><b>Notifications</b><Show when={unread()}><button class="ghost" onClick={() => setSeen(Date.now())}>Tout marquer lu</button></Show></header>
          <ul class="notif-list">
            <For each={important().slice(0, 20)} fallback={<li class="empty">Aucune alerte pour l'instant.</li>}>{(a) =>
              <li class={`${a.severity} ${time(a) > seen() ? "unread" : ""}`}>
                <span class="dot" />
                <span><b>{ALERT_TYPE[a.alert_type] ?? a.alert_type}</b>{a.message}</span>
                <time title={dateTime(a.detected_at)}>{ago(a.detected_at)}</time>
              </li>}</For>
          </ul>
          <footer><A href="/" onClick={close}>Voir le journal des alertes</A></footer>
        </div>
      </Show>
    </div>
  );
}

function Shell(props: { children: JSX.Element }) {
  // La disparition de la session démonte Shell ; arrêter aussi les singletons globaux (polling et flux SSE).
  onCleanup(() => { resetTodo(); resetAlerts(); });
  const location = useLocation();
  const { counts } = todo();
  const { latest, dismiss, muted, toggleMute } = liveAlerts();
  const [me] = createResource(async () => (await authApi.GET("/auth/me")).data as unknown as Me);
  const [palette, setPalette] = createSignal(false);
  const [rail, setRail] = stored("watchstore.sidebar.rail", false);
  const [closedGroups, setClosedGroups] = stored<string[]>("watchstore.sidebar.closed", []);
  const [drawer, setDrawer] = createSignal(false);
  const routing = useIsRouting();   // vrai pendant le chargement d'une page (code découpé par onglet)
  const sections = () => SECTIONS.map((s) => ({ ...s, tabs: s.tabs.filter((t) => hasRole(...t.roles)) })).filter((s) => s.tabs.length);
  const flat = () => sections().flatMap((s) => s.tabs.map((t) => ({ path: t.path, label: t.label, section: s.title })));
  const current = () => flat().find((t) => t.path === location.pathname) ?? flat()[0];
  // Accordéon : une section reste ouverte si elle contient la page affichée ; le choix est mémorisé
  const isOpen = (s: { title: string; tabs: { path: string }[] }) => !closedGroups().includes(s.title) || s.tabs.some((t) => t.path === location.pathname);
  const toggleGroup = (title: string) =>
    setClosedGroups(closedGroups().includes(title) ? closedGroups().filter((t) => t !== title) : [...closedGroups(), title]);
  const name = () => me()?.display_name ?? ROLE_LABELS[session()!.roles[0]!] ?? "Compte";
  const signOut = () => logout();
  onMount(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((p) => !p); }
      if (e.key === "Escape") setDrawer(false);
    };
    window.addEventListener("keydown", key);
    onCleanup(() => window.removeEventListener("keydown", key));
  });
  return (
    <div class="shell" classList={{ rail: rail(), drawer: drawer() }}>
      <div class="backdrop" onClick={() => setDrawer(false)} aria-hidden="true" />
      <aside class="sidebar" aria-label="Navigation">
        <div class="sb-head">
          <A href="/" class="brand" onClick={() => setDrawer(false)}><Logo /><span>WatchStore</span></A>
          <button class="sb-btn sb-collapse tip-right" onClick={() => setRail(!rail())} aria-label={rail() ? "Déplier le menu" : "Replier le menu"}
            data-tip={rail() ? "Déplier le menu" : "Replier le menu"}>
            {svg(rail() ? "m13 17 5-5-5-5M6 17l5-5-5-5" : "m11 17-5-5 5-5M18 17l-5-5 5-5", 14)}
          </button>
        </div>
        <nav class="sb-nav" aria-label="Navigation principale">
          <For each={sections()}>{(s) =>
            <div>
              <button class="sb-group-btn" aria-expanded={isOpen(s)} onClick={() => toggleGroup(s.title)}>
                <span>{s.title}</span>{svg("m6 9 6 6 6-6", 12)}
              </button>
              <div class="sb-items" classList={{ closed: !isOpen(s) }}>
                <div>
                  <For each={s.tabs}>{(t) =>
                    <A href={t.path} end={t.path === "/"} class="sb-link tip-right" activeClass="active" data-tip={t.label}
                      onClick={() => setDrawer(false)} tabindex={isOpen(s) || rail() ? 0 : -1}>
                      {t.icon()}<span class="sb-label">{t.label}</span>
                      <Show when={t.badge && counts() && t.badge(counts()!) > 0}>
                        <b class={`pill ${t.tone ?? ""}`} title={t.badgeHelp}>{count(t.badge!(counts()!), t.badgeMore?.(counts()!))}</b>
                      </Show>
                    </A>}</For>
                </div>
              </div>
            </div>}</For>
        </nav>
        <div class="sb-foot">
          <span class="avatar">{initials(name())}</span>
          <span class="who"><b>{name()}</b><small>{session()!.roles.map((r) => ROLE_LABELS[r] ?? r).join(" · ")}</small></span>
          <button class="ghost-icon tip-right" onClick={signOut} aria-label="Se déconnecter" data-tip="Se déconnecter">{svg("M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10", 16)}</button>
        </div>
      </aside>
      <div class="content">
        <header class="topbar">
          <button class="icon burger" onClick={() => setDrawer(true)} aria-label="Ouvrir le menu" aria-expanded={drawer()}>{svg("M4 7h16M4 12h16M4 17h16")}</button>
          <nav class="crumbs" aria-label="Fil d'Ariane"><span>{current()?.section}</span><span aria-hidden="true">›</span><b>{current()?.label}</b></nav>
          <button class="search" onClick={() => setPalette(true)} aria-label="Aller à un écran (Ctrl K)">
            {svg("M11 4.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM16 16l4.5 4.5", 16)}<span>Aller à…</span><kbd>Ctrl K</kbd>
          </button>
          <span class="live tip-below" data-tip="Les alertes arrivent en direct (Server-Sent Events)">LIVE</span>
          <span class="clock"><Clock /></span>
          <button class="icon tip-below" onClick={toggleMute} aria-pressed={!muted()} aria-label={muted() ? "Activer le son des alertes" : "Couper le son des alertes"}
            data-tip={muted() ? "Son des alertes coupé : cliquer pour l'activer" : "Son des alertes activé : cliquer pour le couper"}>{svg(muted() ? SOUND_OFF : SOUND_ON)}</button>
          <ThemeButton />
          <Bell />
          <AccountMenu me={me()} onLogout={signOut} />
          <Show when={routing()}><span class="route-progress" role="progressbar" aria-label="Chargement de la page" /></Show>
        </header>
        <main><ErrorBoundary fallback={(err, reset) => <PageCrash error={err} reset={reset} />}>{props.children}</ErrorBoundary></main>
      </div>
      <Palette open={palette()} onClose={() => setPalette(false)} tabs={flat()} />
      <Show when={latest()}>{(a) =>
        <div class={`toast ${a().severity}`} role="alert">
          <span class="lvl">{SEVERITY[a().severity] ?? a().severity}</span>
          <span class="msg"><b>{ALERT_TYPE[a().alert_type] ?? a().alert_type}</b>{a().message}</span>
          <button class="icon" onClick={dismiss} aria-label="Fermer">{svg("M6 6l12 12M18 6 6 18", 16)}</button>
        </div>}</Show>
    </div>
  );
}

function Layout(props: RouteSectionProps) {
  return <Show when={session()} fallback={<Login />}><Shell>{props.children}</Shell></Show>;
}

export function App() {
  return (
    <Router root={Layout}>
      <Route path="/" component={() => courierOnly() ? <Navigate href="/mes-livraisons" /> : <Overview />} />
      <Route path="/commandes" component={Orders} />
      <Route path="/catalogue" component={Catalog} />
      <Route path="/logistique" component={Logistics} />
      <Route path="/flux" component={Flow} />
      <Route path="/observabilite" component={Observability} />
      <Route path="/outils" component={Tools} />
      <Route path="/admin" component={Admin} />
      <Route path="/livraisons" component={Deliveries} />
      <Route path="/mes-livraisons" component={Courier} />
      <Route path="*" component={NotFound} />
    </Router>
  );
}
