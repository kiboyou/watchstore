/*
 * Vignettes produit des grilles (accueil, liste, « Vous aimerez aussi » de la fiche).
 * ProductCard : lien vers /montre/<productId>, visuel (WatchArt.tsx), marque et catégorie, nom, prix courant,
 *   prix barré et pourcentage de remise si currentPrice < price (promotion calculée par le catalogue).
 * CardSkeletons : n vignettes fantômes pendant le chargement. Entrée : un Product (api.ts) ; aucun appel réseau.
 */
import { A } from "@solidjs/router";
import { For, Show } from "solid-js";
import type { Product } from "./api";
import { categoryLabel, euros } from "./format";
import { WatchVisual } from "./WatchArt";

/** Vignette produit : visuel carré, marque, nom, prix (barré si promotion). */
export function ProductCard(props: { p: Product }) {
  const promo = () => props.p.currentPrice.cents < props.p.price.cents;
  return (
    <A href={`/montre/${props.p.productId}`} class="card" title={`${props.p.brand} ${props.p.name} : voir la fiche`}>
      <div class="card-visual">
        <WatchVisual p={props.p} />
        <Show when={promo()}><span class="flag">−{Math.round(100 * (1 - props.p.currentPrice.cents / props.p.price.cents))} %</span></Show>
      </div>
      <span class="eyebrow">{props.p.brand} · {categoryLabel(props.p.category)}</span>
      <h3>{props.p.name}</h3>
      <span class="price">{euros(props.p.currentPrice.cents)}<Show when={promo()}><s>{euros(props.p.price.cents)}</s></Show></span>
    </A>
  );
}

/** Grille de vignettes fantômes pendant le chargement. */
export function CardSkeletons(props: { n: number }) {
  return (
    <For each={Array.from({ length: props.n })}>{() =>
      <div class="card" aria-hidden="true">
        <div class="card-visual sk" />
        <span class="sk line" style={{ width: "40%" }} /><span class="sk line" style={{ width: "75%" }} /><span class="sk line" style={{ width: "30%" }} />
      </div>}</For>
  );
}
