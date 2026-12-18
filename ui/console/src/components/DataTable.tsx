/*
 * Composants réutilisables des tableaux de la console (aucun appel réseau).
 * DataTable<T> : carte avec filtres, recherche plein texte (searchText), tri par colonne (comparateur `sort`),
 * pagination (10 / 25 / 50 lignes par défaut), actions par ligne, message vide ou lignes fantômes pendant `loading`.
 * Colonne : `help` = « i » d'explication dans l'en-tête ; `csv` = valeur exportée. Avec `exportName`, un bouton
 * « Exporter » télécharge les lignes FILTRÉES en CSV (séparateur « ; », BOM UTF-8 pour Excel, fichier <nom>-AAAA-MM-JJ.csv) ;
 * seules les colonnes ayant `csv` sont exportées.
 * Les lignes arrivent déjà chargées par la page (props.rows) : recherche, tri, pagination et export se font dans le navigateur.
 * Aussi exportés : Select (liste de filtre), Person (avatar à initiales et deux lignes), Pill (pastille ok, warn, bad,
 * info, muted), ICON (tracés SVG des actions) et IconAction (bouton icône avec libellé accessible).
 * Utilisé par les pages Orders, Admin, Flow et Observability.
 */
import { createMemo, createSignal, For, type JSX, Show } from "solid-js";

/** Une colonne : rendu de la cellule, tri optionnel (comparateur), alignement. */
export type Column<T> = {
  key: string;
  label: string;
  render: (row: T) => JSX.Element;
  sort?: (a: T, b: T) => number;
  align?: "right";
  width?: string;
  /** Explication affichée au survol de l'en-tête. */
  help?: string;
  /** Valeur exportée en CSV ; sans elle, la colonne n'est pas exportée. */
  csv?: (row: T) => string | number | null | undefined;
};

type Props<T> = {
  rows: T[] | undefined;
  columns: Column<T>[];
  rowKey: (row: T) => string;
  /** Texte cherché par la barre de recherche (nom, e-mail, référence…). Sans lui, pas de recherche. */
  searchText?: (row: T) => string;
  searchPlaceholder?: string;
  /** Listes déroulantes et autres filtres, à gauche de la recherche. */
  filters?: JSX.Element;
  actions?: (row: T) => JSX.Element;
  rowClass?: (row: T) => string;
  defaultSort?: { key: string; dir: "asc" | "desc" };
  pageSizes?: number[];
  empty?: string;
  loading?: boolean;
  /** Nom du fichier CSV (sans extension) : affiche le bouton « Exporter ». */
  exportName?: string;
};

const cell = (v: string | number | null | undefined) => { const s = String(v ?? ""); return /[";\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };

/** Télécharge les lignes en CSV (séparateur « ; » et BOM : Excel en français l'ouvre directement). */
function downloadCsv<T>(name: string, columns: Column<T>[], rows: T[]) {
  const cols = columns.filter((c) => c.csv);
  const lines = [cols.map((c) => cell(c.label)).join(";"), ...rows.map((r) => cols.map((c) => cell(c.csv!(r))).join(";"))];
  const url = URL.createObjectURL(new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: `${name}-${new Date().toISOString().slice(0, 10)}.csv` });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Tableau de la console : carte avec barre de filtres, recherche, tri par colonne, pagination et actions par ligne. */
export function DataTable<T>(props: Props<T>) {
  const sizes = () => props.pageSizes ?? [10, 25, 50];
  const [q, setQ] = createSignal("");
  const [size, setSize] = createSignal(sizes()[0]!);
  const [page, setPage] = createSignal(0);
  const [sort, setSort] = createSignal(props.defaultSort ?? null);

  const filtered = createMemo(() => {
    const needle = q().trim().toLowerCase();
    let rows = props.rows ?? [];
    if (needle && props.searchText) rows = rows.filter((r) => props.searchText!(r).toLowerCase().includes(needle));
    const s = sort(), col = s && props.columns.find((c) => c.key === s.key);
    if (s && col?.sort) rows = [...rows].sort((a, b) => (s.dir === "asc" ? 1 : -1) * col.sort!(a, b));
    return rows;
  });
  const pages = () => Math.max(1, Math.ceil(filtered().length / size()));
  const current = () => Math.min(page(), pages() - 1);
  const visible = () => filtered().slice(current() * size(), (current() + 1) * size());
  const toggle = (c: Column<T>) => {
    if (!c.sort) return;
    const s = sort();
    setSort(s?.key === c.key ? { key: c.key, dir: s.dir === "asc" ? "desc" : "asc" } : { key: c.key, dir: "desc" });
  };

  return (
    <div class={`dt card ${props.loading ? "busy" : ""} ${props.filters ? "filtered" : ""}`} aria-busy={!!props.loading}>
      <Show when={props.filters || props.searchText || props.exportName}>
        <div class="dt-filters">
          {props.filters}
          <label class="select">
            <span class="sr-only">Lignes par page</span>
            <select value={size()} onChange={(e) => { setSize(Number(e.currentTarget.value)); setPage(0); }}>
              <For each={sizes()}>{(n) => <option value={n}>{n} par page</option>}</For>
            </select>
          </label>
          <Show when={props.searchText}>
            <label class="dt-search">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
              <span class="sr-only">Rechercher</span>
              <input type="search" placeholder={props.searchPlaceholder ?? "Rechercher…"} value={q()} onInput={(e) => { setQ(e.currentTarget.value); setPage(0); }} />
            </label>
          </Show>
          <Show when={props.exportName}>
            <button type="button" class="dt-export" disabled={!filtered().length} onClick={() => downloadCsv(props.exportName!, props.columns, filtered())}
              data-tip={`Télécharger les ${filtered().length} lignes filtrées (CSV, ouvrable dans Excel)`}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 4v11M7 10l5 5 5-5M5 20h14" /></svg>
              Exporter
            </button>
          </Show>
        </div>
      </Show>
      <div class="dt-scroll">
        <table>
          <thead>
            <tr>
              <For each={props.columns}>{(c) =>
                <th class={`${c.align === "right" ? "num" : ""} ${c.sort ? "sortable" : ""} ${sort()?.key === c.key ? "sorted" : ""}`} style={c.width ? { width: c.width } : {}}
                  aria-sort={sort()?.key === c.key ? (sort()!.dir === "asc" ? "ascending" : "descending") : undefined}>
                  <span class="th-in">
                    <Show when={c.sort} fallback={c.label}>
                      <button onClick={() => toggle(c)} title={`Trier par « ${c.label} »`}>{c.label}<span class="arrow" aria-hidden="true">{sort()?.key === c.key ? (sort()!.dir === "asc" ? "↑" : "↓") : "↕"}</span></button>
                    </Show>
                    <Show when={c.help}><span class="hint-i tip-below" tabindex="0" role="img" aria-label={c.help} data-tip={c.help}>i</span></Show>
                  </span>
                </th>}</For>
              <Show when={props.actions}><th class="num dt-action-col"><span class="sr-only">Actions</span></th></Show>
            </tr>
          </thead>
          <tbody>
            <For each={visible()} fallback={
              <Show when={props.loading} fallback={
                <tr><td class="dt-empty" colspan={props.columns.length + (props.actions ? 1 : 0)}>{props.empty ?? "Aucune ligne."}</td></tr>}>
                <For each={[0, 1, 2, 3, 4]}>{() =>
                  <tr class="dt-skeleton" aria-hidden="true">
                    <For each={props.columns}>{() => <td><span class="skeleton" /></td>}</For>
                    <Show when={props.actions}><td class="dt-action-col" /></Show>
                  </tr>}</For>
              </Show>}>{(r) =>
              <tr class={props.rowClass?.(r) ?? ""}>
                <For each={props.columns}>{(c) => <td class={c.align === "right" ? "num" : ""}>{c.render(r)}</td>}</For>
                <Show when={props.actions}><td class="num dt-action-col"><div class="dt-actions">{props.actions!(r)}</div></td></Show>
              </tr>}</For>
          </tbody>
        </table>
      </div>
      <div class="dt-footer">
        <span role="status">{filtered().length ? `${current() * size() + 1}–${Math.min((current() + 1) * size(), filtered().length)} sur ${filtered().length}` : props.loading ? "Chargement…" : "0 ligne"}</span>
        <div class="dt-pages">
          <button class="icon" disabled={current() === 0} onClick={() => setPage(current() - 1)} aria-label="Page précédente">‹</button>
          <span>{current() + 1} / {pages()}</span>
          <button class="icon" disabled={current() >= pages() - 1} onClick={() => setPage(current() + 1)} aria-label="Page suivante">›</button>
        </div>
      </div>
    </div>
  );
}

/** Liste déroulante de filtre, au style des tableaux. */
export function Select(props: { label: string; value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return (
    <label class="select">
      <span class="sr-only">{props.label}</span>
      <select value={props.value} onChange={(e) => props.onChange(e.currentTarget.value)}>
        <For each={props.options}>{([v, l]) => <option value={v}>{l}</option>}</For>
      </select>
    </label>
  );
}

const initials = (s: string) => s.split(/[\s.@_-]+/).filter(Boolean).map((p) => p[0]).join("").slice(0, 2).toUpperCase();

/** Avatar à initiales + nom + ligne secondaire (e-mail, référence…). */
export function Person(props: { name: string; sub?: JSX.Element }) {
  return (
    <div class="person">
      <span class="avatar soft">{initials(props.name)}</span>
      <span><b>{props.name}</b><Show when={props.sub}><small>{props.sub}</small></Show></span>
    </div>
  );
}

const PILL_ICONS: Record<string, string> = {
  ok: "M20 6 9 17l-5-5", warn: "M12 8v5M12 16h.01", bad: "M6 6l12 12M18 6 6 18", info: "M12 7v5l3 2", muted: "M5 12h14",
};
/** Pastille de statut avec icône : tone = ok | warn | bad | info | muted. */
export function Pill(props: { tone: "ok" | "warn" | "bad" | "info" | "muted"; children: JSX.Element }) {
  return (
    <span class={`pill-status ${props.tone}`}>
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d={PILL_ICONS[props.tone]} /></svg>
      {props.children}
    </span>
  );
}

export const ICON = {
  view: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  key: "M15 7a4 4 0 1 1-3.9 4.9L3 20v-3h3v-3h3l1.1-1.1A4 4 0 0 1 15 7zM16 9h.01",
  ban: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM5.6 5.6l12.8 12.8",
  restore: "M3 12a9 9 0 1 0 3-6.7M3 4v5h5",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6",
  box: "M4 7l8-4 8 4v10l-8 4-8-4zM4 7l8 4 8-4M12 11v10",
  truck: "M3 6h11v10H3zM14 9h4l3 3v4h-7M7 18a2 2 0 1 0 0-.01M17 18a2 2 0 1 0 0-.01",
  done: "M20 6 9 17l-5-5",
  cancel: "M6 6l12 12M18 6 6 18",
  trace: "M3 12h4l3-7 4 14 3-7h4",
};

/** Bouton d'action en icône (bulle d'aide = libellé ; danger = rouge au survol). */
export function IconAction(props: { icon: string; label: string; onClick: () => void; danger?: boolean; disabled?: boolean }) {
  return (
    <button class={`act ${props.danger ? "danger" : ""}`} onClick={props.onClick} disabled={props.disabled} title={props.label} aria-label={props.label}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={props.icon} /></svg>
    </button>
  );
}
