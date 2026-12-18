/*
 * Liste des montres (route /montres/:category?), avec filtre de catégorie, recherche et tri.
 * Entrées : paramètre d'URL category (automatique, quartz, connectee, bracelet), ?q= (recherche de l'en-tête),
 *   ?tri= (nouveautes, prix-croissant, prix-decroissant, nom : clés de SORTS côté shop).
 * Appel : api.products({ category, search, sort }) -> GET /api/products (100 produits au plus, filtre ACTIVE).
 * Affiche : fil d'Ariane, puces de catégorie, nombre de montres, grille de ProductCard (squelettes pendant le chargement).
 */
import { useParams, useSearchParams } from "@solidjs/router";
import { createResource, For, Show } from "solid-js";
import { ErrorState } from "../components/ErrorState";
import { api } from "../api";
import { CATEGORIES } from "../format";
import { CardSkeletons, ProductCard } from "../ProductCard";

const SORTS = [["nouveautes", "Nouveautés"], ["prix-croissant", "Prix croissant"], ["prix-decroissant", "Prix décroissant"], ["nom", "Nom (A à Z)"]] as const;

export default function Listing() {
  const params = useParams();
  const [query, setQuery] = useSearchParams();
  const cat = () => CATEGORIES.find((c) => c.id === params.category);
  const [list, { refetch }] = createResource(() => ({ category: cat()?.api, search: (query.q as string) || undefined, sort: (query.tri as string) || "nouveautes" }), api.products);
  return (
    <section class="section">
      <nav class="crumbs" aria-label="Fil d'Ariane"><a href="/">Accueil</a> / <span>{cat()?.label ?? "Toutes les montres"}</span></nav>
      <header class="listing-head">
        <div>
          <h1>{query.q ? `« ${query.q} »` : cat()?.label ?? "Toutes les montres"}</h1>
          <p class="muted">{cat()?.blurb ?? "Notre sélection complète, livrée gratuitement."}</p>
        </div>
        <label class="sort" title="Changer l'ordre des montres">
          <span>Trier par</span>
          <select value={(query.tri as string) || "nouveautes"} onChange={(e) => setQuery({ tri: e.currentTarget.value })}>
            <For each={SORTS}>{([v, l]) => <option value={v}>{l}</option>}</For>
          </select>
        </label>
      </header>
      <div class="chips" role="group" aria-label="Catégorie">
        <a href="/montres" class={!cat() ? "on" : ""} title="Toutes les catégories">Toutes</a>
        <For each={CATEGORIES}>{(c) => <a href={`/montres/${c.id}`} class={cat()?.id === c.id ? "on" : ""} title={c.blurb}>{c.label}</a>}</For>
      </div>
      <p class="count muted" aria-live="polite">{list.loading ? "Chargement…" : `${list()?.items.length ?? 0} montre${(list()?.items.length ?? 0) > 1 ? "s" : ""}`}</p>
      <div class="grid">
        <Show when={!list.loading} fallback={<CardSkeletons n={8} />}>
          <Show when={!list.error} fallback={<ErrorState error={list.error} title="Le catalogue ne répond pas" onRetry={refetch} />}>
            <For each={list()?.items} fallback={<p class="muted">Aucune montre ne correspond à votre recherche.</p>}>{(p) => <ProductCard p={p} />}</For>
          </Show>
        </Show>
      </div>
    </section>
  );
}
