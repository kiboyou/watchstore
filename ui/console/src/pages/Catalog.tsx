/*
 * Onglet « Catalogue » (route /catalogue ; admin, catalog_manager, analyst, logistics).
 * Lecture : GraphQL POST /v1/catalog/graphql, products(filter: {search, category, status: ACTIVE}, first: 50) avec
 * l'union des attributs (AutomaticAttributes, QuartzAttributes, SmartAttributes, StrapAttributes) : chaque type de
 * montre ne demande que ses propres champs. Recherche (validée par Entrée) et filtre de catégorie.
 * Affiche prix courant et prix barré (promotion), stock total (totalAvailable) avec un repère « BAS » à 5 pièces
 * ou moins (affichage seulement : la vraie alerte de stock vient d'Inventory et de Spark).
 * Création et modification : ProductForm, boutons visibles pour admin et catalog_manager seulement (RoleGuard).
 */
import { createResource, createSignal, For, Show } from "solid-js";
import { gql } from "../api/client";
import { RoleGuard } from "../components/RoleGuard";
import { ProductForm } from "../components/ProductForm";
import { Empty, pending, SkeletonCards, Hint } from "../components/Loader";
import { euros } from "../lib/format";

type Product = {
  productId: string; name: string; brand: string; category: string; status: string; totalAvailable: number;
  price: { cents: number }; currentPrice: { cents: number };
  attributes: Record<string, unknown> & { __typename: string };
};

// L'écran demande exactement les champs utiles à chaque type de montre (union GraphQL du contrat)
const LIST = `query($search: String, $category: Category) {
  products(filter: { search: $search, category: $category, status: ACTIVE }, first: 50) { edges { node {
    productId name brand category status totalAvailable price { cents } currentPrice { cents }
    attributes { __typename
      ... on AutomaticAttributes { calibre reserveMarcheH diametreMm }
      ... on QuartzAttributes { typePile diametreMm }
      ... on SmartAttributes { autonomieJours capteurs }
      ... on StrapAttributes { largeurMm matiere } } } } } }`;

const CATEGORIES = [["", "Toutes"], ["AUTOMATIQUE", "Automatique"], ["QUARTZ", "Quartz"], ["CONNECTEE", "Connectée"], ["BRACELET", "Bracelets"]] as const;
const LOW_STOCK = 5;   // affichage seulement : la vraie alerte vient du service Inventory

/** Onglet 3 : catalogue (service PHP, GraphQL), formulaire de création et modification. */
export default function Catalog() {
  const [search, setSearch] = createSignal("");
  const [category, setCategory] = createSignal("");
  const [editing, setEditing] = createSignal<string | null>(null);
  const [data, { refetch }] = createResource(() => ({ s: search(), c: category() }),
    ({ s, c }) => gql<{ products: { edges: { node: Product }[] } }>(LIST, { search: s || null, category: c || null }));
  const summary = (a: Product["attributes"]) =>
    Object.entries(a).filter(([k]) => k !== "__typename").map(([k, v]) => `${k} : ${Array.isArray(v) ? v.join(", ") : v}`).join(" · ");
  const products = () => data()?.products.edges.map((e) => e.node) ?? [];

  return (
    <section>
      <h2>Catalogue <Hint text="Montres actives du site (service Catalogue, GraphQL sur MongoDB). Le stock affiché est la somme de tous les entrepôts." below /><span class="attrs mono">{pending(data) ? "chargement…" : `${products().length} montres actives`}</span>
        <RoleGuard roles={["admin", "catalog_manager"]}>
          <button style={{ "margin-left": "auto" }} onClick={() => setEditing("new")}>+ Nouvelle montre</button>
        </RoleGuard>
      </h2>
      <div class="toolbar">
        <input type="search" aria-label="Rechercher une montre" title="Recherche plein texte sur le nom, la marque et la description (Entrée pour lancer)" placeholder="> automatique acier, connectée GPS…" onChange={(e) => setSearch(e.currentTarget.value)} />
        <div class="chips" role="group" aria-label="Catégorie">
          <For each={CATEGORIES}>{([id, label]) =>
            <button aria-pressed={category() === id} onClick={() => setCategory(id)}>{label}</button>}</For>
        </div>
      </div>
      <Show when={editing()}>
        <ProductForm productId={editing() === "new" ? null : editing()} onDone={() => { setEditing(null); refetch(); }} />
      </Show>
      <div class={`products ${data.loading && !pending(data) ? "dimmed" : ""}`} aria-busy={data.loading}>
        <Show when={pending(data)}><SkeletonCards count={6} /></Show>
        <For each={products()} fallback={<Show when={!data.loading}><Empty loading={false}>Aucune montre ne correspond.</Empty></Show>}>{(p) => {
          const promo = p.currentPrice.cents < p.price.cents;
          const low = p.totalAvailable <= LOW_STOCK;
          return (
            <article class="product">
              <header>{p.productId}<span class="tag">{CATEGORIES.find(([id]) => id === p.category)?.[1] ?? p.category}</span></header>
              <div>
                <span class="brandname">{p.brand}</span>
                <h4>{p.name}</h4>
                <span class="attrs">{summary(p.attributes)}</span>
              </div>
              <div class="price">
                {euros(p.currentPrice.cents)}
                <Show when={promo}><s>{euros(p.price.cents)}</s><em>−{Math.round(100 * (1 - p.currentPrice.cents / p.price.cents))} %</em></Show>
              </div>
              <div class={`meter ${low ? "low" : ""}`}>
                <div><span>STOCK</span><b>{low ? `${p.totalAvailable} · BAS` : `${p.totalAvailable} pièces`}</b></div>
                <div class="gauge"><div style={{ width: `${Math.min(100, (100 * p.totalAvailable) / 40)}%` }} /></div>
              </div>
              <RoleGuard roles={["admin", "catalog_manager"]}>
                <button class="ghost" onClick={() => setEditing(p.productId)}>Modifier</button>
              </RoleGuard>
            </article>
          );
        }}</For>
      </div>
    </section>
  );
}
