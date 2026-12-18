/*
 * Page d'accueil (route /, seule page chargée d'emblée par App.tsx).
 * Entrée : api.products({ sort: "nouveautes" }) -> GET /api/products?sort=nouveautes (shop -> GraphQL du catalogue,
 *   produits ACTIVE seulement) ; en cas d'erreur, liste vide et message « catalogue momentanément indisponible ».
 * Affiche : visuel de la première nouveauté (WatchArt), quatre univers (format.ts CATEGORIES -> /montres/<id>),
 *   les 8 premières nouveautés (ProductCard), et les engagements (livraison, retours, paiement).
 */
import { A } from "@solidjs/router";
import { createResource, For, Show } from "solid-js";
import { ErrorState } from "../components/ErrorState";
import { api } from "../api";
import { I, Icon } from "../icons";
import { CATEGORIES } from "../format";
import { CardSkeletons, ProductCard } from "../ProductCard";
import { WatchVisual } from "../WatchArt";

export default function Home() {
  const [list, { refetch }] = createResource(() => api.products({ sort: "nouveautes" }));
  const hero = () => list()?.items[0];
  return (
    <>
      <section class="hero">
        <div class="hero-text">
          <span class="eyebrow">Nouvelle sélection</span>
          <h1>Le temps, choisi avec soin.</h1>
          <p>Automatiques, quartz, connectées : des montres de caractère, sélectionnées pour durer et livrées gratuitement.</p>
          <div class="hero-cta">
            <A href="/montres" class="btn" title="Voir toutes les montres">Découvrir la collection</A>
            <A href="/montres/automatique" class="btn ghost" title="Montres à mouvement automatique">Les automatiques</A>
          </div>
        </div>
        <div class="hero-visual">
          <Show when={hero()} fallback={<div class="sk round" />}>{(p) => <WatchVisual p={p()} eager />}</Show>
        </div>
      </section>

      <section class="section">
        <h2 class="section-title">Nos univers</h2>
        <div class="universes">
          <For each={CATEGORIES}>{(c) =>
            <A href={`/montres/${c.id}`} class="universe" title={c.blurb}>
              <b>{c.label}</b><span>{c.blurb}</span><em>Explorer →</em>
            </A>}</For>
        </div>
      </section>

      <section class="section">
        <div class="section-head"><h2 class="section-title">Nouveautés</h2><A href="/montres" class="link">Tout voir</A></div>
        <div class="grid">
          <Show when={!list.loading} fallback={<CardSkeletons n={4} />}>
            <Show when={!list.error} fallback={<ErrorState error={list.error} title="Le catalogue ne répond pas" onRetry={refetch} />}>
              <For each={list()?.items.slice(0, 8)}>{(p) => <ProductCard p={p} />}</For>
            </Show>
          </Show>
        </div>
      </section>

      <section class="promises">
        <div title="Livraison gratuite en France métropolitaine"><Icon d={I.truck} /><b>Livraison offerte</b><span>Expédiée sous 48 h depuis nos entrepôts</span></div>
        <div title="Retour gratuit sous 30 jours"><Icon d={I.back} /><b>Retours sous 30 jours</b><span>Satisfait ou remboursé</span></div>
        <div title="Paiement chiffré, aucun numéro de carte stocké"><Icon d={I.shield} /><b>Paiement sécurisé</b><span>Votre numéro de carte n'est jamais conservé</span></div>
      </section>
    </>
  );
}
