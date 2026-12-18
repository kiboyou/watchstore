/*
 * Onglet « Observabilité » (route /observabilite, rôle admin) : santé des services, logs de tout le système, audit.
 * Santé : GET /v1/platform/health (Dashboard, d'après Prometheus), rafraîchie toutes les 5 s ; vide sans le profil obs.
 * Logs : GET /v1/logs/services et GET /v1/logs/search (service, level, text, trace_id, limit 200). L'écran n'envoie que
 * des filtres, jamais de LogQL : la requête Loki est construite et validée par le service Logs (affichée à l'écran).
 * « suivre la requête » relance la recherche sur le trace_id lu dans une ligne de log JSON.
 * Audit : GET /v1/audit?limit=50 et GET /v1/audit/verify (contrôle de la chaîne d'empreintes : valid, checked, broken_at_id).
 * Export CSV (DataTable exportName) : sante-services et audit ; « Recherche dans les logs… » pendant une recherche.
 */
import { createResource, createSignal, For, onCleanup, onMount, Show } from "solid-js";
import { dashboardApi, logsApi } from "../api/client";
import { ago, dateTime } from "../lib/format";
import { DataTable, ICON, IconAction, Person, Pill } from "../components/DataTable";
import { Loading, Hint } from "../components/Loader";

type Health = { target: string; job: string; service: string; language: string | null; status: "ok" | "degraded" };
type Line = { ts: string; service?: string; language?: string; level?: string; line: string };
type Audit = { id: number; occurred_at: string; service: string; action: string; user_sub: string | null; http_code: number | null; path: string | null };

/** Onglet 5 (admin) : santé des services, logs de tout le système, journal d'audit. */
export default function Observability() {
  const [health, { refetch }] = createResource(async () => (await dashboardApi.GET("/platform/health")).data as unknown as Health[]);
  onMount(() => { const t = setInterval(refetch, 5_000); onCleanup(() => clearInterval(t)); });

  // Recherche : l'écran envoie des filtres, jamais une requête LogQL (construite et validée par le service Logs)
  const [filters, setFilters] = createSignal<{ service?: string; level?: string; text?: string; trace_id?: string }>({ level: "error" });
  const [logs] = createResource(filters, async (f) => {
    const query: Record<string, unknown> = { limit: 200 };
    if (f.service) query.service = [f.service];
    if (f.level) query.level = [f.level];
    if (f.text) query.text = f.text;
    if (f.trace_id) query.trace_id = f.trace_id;
    const r = await logsApi.GET("/logs/search", { params: { query: query as never } });
    return { lines: (r.data?.lines ?? []) as Line[], query: r.data?.query ?? "", error: r.error ? "Filtre invalide" : null };
  });
  const [services] = createResource(async () => (await logsApi.GET("/logs/services")).data ?? []);
  const [audit] = createResource(async () => (await logsApi.GET("/audit", { params: { query: { limit: 50 } } })).data as unknown as Audit[]);
  const [integrity, setIntegrity] = createSignal<string | null>(null);

  async function checkChain() {
    const r = (await logsApi.GET("/audit/verify")).data;
    setIntegrity(r?.valid ? `Chaîne intacte (${r.checked} entrées vérifiées)` : `Altération détectée à l'entrée ${r?.broken_at_id}`);
  }
  const traceOf = (line: string) => { try { return JSON.parse(line).trace_id as string | null; } catch { return null; } };

  return (
    <section>
      <header class="pagehead">
        <div>
          <h2>Observabilité <Hint text="Santé des services (Prometheus), recherche dans les logs (Loki) et journal d'audit chaîné." below /></h2>
          <p>Santé des services (Prometheus), recherche dans les logs de tout le système (Loki) et journal d'audit chaîné. Consoles : onglet Outils.</p>
        </div>
      </header>
      <div class="obs-table">
      <DataTable
        rows={health()}
        loading={health.loading}
        rowKey={(h) => h.target}
        searchText={(h) => `${h.service} ${h.language ?? ""} ${h.target}`}
        searchPlaceholder="Service…"
        defaultSort={{ key: "status", dir: "asc" }}
        pageSizes={[25, 50]}
        empty="Prometheus ne répond pas (profil obs arrêté ?)."
        exportName="sante-services"
        columns={[
          { key: "service", label: "Service", csv: (h) => h.service, sort: (a, b) => a.service.localeCompare(b.service), render: (h) => <Person name={h.service} sub={h.target} /> },
          { key: "status", label: "Statut", help: "Vu par Prometheus : « Dégradé » si le service ne répond plus à /healthz ou /metrics.", csv: (h) => h.status, sort: (a, b) => a.status.localeCompare(b.status),
            render: (h) => <Pill tone={h.status === "ok" ? "ok" : "warn"}>{h.status === "ok" ? "Opérationnel" : "Dégradé"}</Pill> },
          { key: "lang", label: "Technologie", render: (h) => <span class="tag">{h.language ?? "infra"}</span> },
          { key: "job", label: "Collecte", help: "Nom du job Prometheus qui collecte les métriques de ce service.", csv: (h) => h.job, render: (h) => <span class="mono">{h.job}</span> },
        ]}
      />
      </div>

      <h3>Logs de tout le système <Hint text="Recherche dans Loki : filtrez par service, niveau, texte ou trace_id pour suivre une requête." /></h3>
      <form class="card logfilters" onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        const v = (k: string) => (String(f.get(k) ?? "").trim() || undefined);
        setFilters({ service: v("service"), level: v("level"), text: v("text"), trace_id: v("trace_id") });
      }}>
        <select name="service" title="Limiter aux logs d'un service"><option value="">Tous les services</option><For each={services() ?? []}>{(s) => <option>{s}</option>}</For></select>
        <select name="level" title="Niveau minimal des logs affichés"><option value="">Tous les niveaux</option><For each={["critical", "error", "warning", "info", "debug"]}>{(l) => <option selected={l === "error"}>{l}</option>}</For></select>
        <input name="text" placeholder="Texte" maxLength={200} title="Mot ou expression cherché dans le message (filtre Loki)" />
        <input name="trace_id" placeholder="trace_id (32 caractères)" title="Identifiant OpenTelemetry : suit une requête à travers tous les services" value={filters().trace_id ?? ""} />
        <button type="submit">Rechercher</button>
      </form>
      <Show when={logs()?.error}><p class="error">{logs()!.error}</p></Show>
      <p class="attrs">Requête générée : <code>{logs()?.query}</code></p>
      <Show when={logs.loading}><Loading label="Recherche dans les logs…" /></Show>
      <div class={`loglines ${logs.loading ? "dimmed" : ""}`}><For each={logs()?.lines ?? []}>{(l) =>
        <div class={`logline ${l.level}`}>
          <small>{dateTime(l.ts)}</small> <b>{l.service}</b> <span class="badge">{l.language}</span> <span>{l.line}</span>
          <Show when={traceOf(l.line)}>{(t) =>
            <button type="button" onClick={() => setFilters({ trace_id: t() })}>suivre la requête</button>}</Show>
        </div>}</For></div>

      <h3>Journal d'audit <Hint text="Événements de sécurité chaînés par empreinte : toute modification après coup casse la chaîne." /><button onClick={checkChain} title="Recalcule la chaîne d'empreintes pour vérifier qu'aucune ligne n'a été modifiée">Vérifier l'intégrité</button> <Show when={integrity()}><span class="badge">{integrity()}</span></Show></h3>
      <div class="obs-table">
      <DataTable
        rows={audit()}
        loading={audit.loading}
        rowKey={(a) => String(a.id)}
        searchText={(a) => `${a.service} ${a.action} ${a.user_sub ?? ""} ${a.path ?? ""}`}
        searchPlaceholder="Service, action, compte, chemin…"
        defaultSort={{ key: "when", dir: "desc" }}
        empty="Journal d'audit vide (le profil stream est-il lancé ?)."
        exportName="audit"
        columns={[
          { key: "action", label: "Action", help: "Événement de sécurité enregistré (connexion, changement de rôle, accès refusé…).", csv: (a) => `${a.action} (${a.service})`, sort: (a, b) => a.action.localeCompare(b.action), render: (a) => <Person name={a.action} sub={a.service} /> },
          { key: "code", label: "Résultat", csv: (a) => a.http_code ?? "événement", sort: (a, b) => (a.http_code ?? 0) - (b.http_code ?? 0),
            render: (a) => a.http_code == null ? <Pill tone="info">événement</Pill> : <Pill tone={a.http_code >= 400 ? "bad" : "ok"}>{a.http_code}</Pill> },
          { key: "who", label: "Compte", csv: (a) => a.user_sub ?? "", render: (a) => <span class="mono">{a.user_sub ?? "-"}</span> },
          { key: "path", label: "Chemin", render: (a) => <span class="mono">{a.path ?? ""}</span> },
          { key: "when", label: "Quand", csv: (a) => dateTime(a.occurred_at), sort: (a, b) => a.occurred_at.localeCompare(b.occurred_at),
            render: (a) => <span class="cell2"><b>{ago(a.occurred_at)}</b><small>{dateTime(a.occurred_at)}</small></span> },
        ]}
        actions={(a) => <Show when={a.path}><IconAction icon={ICON.view} label="Voir les logs de ce service" onClick={() => setFilters({ service: a.service })} /></Show>}
      />
      </div>
    </section>
  );
}
