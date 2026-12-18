/*
 * Fiche produit (route /montre/:id).
 * Appels : api.product(id) -> GET /api/products/{id} (shop : productsByIds GraphQL, 404 si inactif, plus
 *   available = somme du stock disponible des entrepôts lue à Inventory) ; api.products({ category }) pour
 *   « Vous aimerez aussi » (4 montres de la même catégorie).
 * Affiche : galerie (vues main et dial, WatchArt), prix et remise, disponibilité (rupture, « plus que n » si ≤ 3, en stock),
 *   choix de quantité (1 à min(10, stock)), ajout au panier (store.add), accordéons description / caractéristiques
 *   (format.ts attrList) / livraison / entretien.
 * Le stock affiché est indicatif : la réservation réelle est faite par la Saga au paiement (409 INSUFFICIENT_STOCK sinon).
 */
import { A, useParams } from "@solidjs/router";
import { createResource, createSignal, For, Show } from "solid-js";
import { ErrorState } from "../components/ErrorState";
import { api, ApiError } from "../api";
import { attrList, categoryLabel, CATEGORIES, euros } from "../format";
import { I, Icon } from "../icons";
import { CardSkeletons, ProductCard } from "../ProductCard";
import { store } from "../store";
import { WatchVisual } from "../WatchArt";

const VIEWS = [["main", "Vue de face"], ["dial", "Détail du cadran"]] as const;

function Accordion(props: { title: string; open?: boolean; children: any }) {
  const [open, setOpen] = createSignal(!!props.open);
  return (
    <div class="acc">
      <button class="acc-head" aria-expanded={open()} onClick={() => setOpen(!open())} title={open() ? `Masquer : ${props.title}` : `Afficher : ${props.title}`}>
        <span>{props.title}</span><span class="acc-sign" aria-hidden="true">{open() ? "−" : "+"}</span>
      </button>
      <Show when={open()}><div class="acc-body">{props.children}</div></Show>
    </div>
  );
}

export default function ProductPage() {
  const params = useParams();
  const [p, { refetch }] = createResource(() => params.id, api.product);
  const [related] = createResource(() => p()?.category, (category) => api.products({ category }).catch(() => ({ items: [], total: 0 })));
  const [view, setView] = createSignal<string>("main");
  const [qty, setQty] = createSignal(1);
  const stockLabel = () => {
    const n = p()?.available ?? 0;
    return n <= 0 ? { cls: "out", text: "Rupture de stock" } : n <= 3 ? { cls: "low", text: `Plus que ${n} en stock` } : { cls: "ok", text: "En stock, expédiée sous 48 h" };
  };
  const cat = () => CATEGORIES.find((c) => c.api === p()?.category);

  return (
    <section class="section">
      <Show when={!p.error} fallback={(p.error as ApiError)?.status === 404
        ? <div class="notfound"><h1>Montre introuvable</h1><p class="muted">{p.error?.message}</p><A href="/montres" class="btn">Voir toutes les montres</A></div>
        : <ErrorState error={p.error} title="Impossible d'afficher cette montre" onRetry={refetch} />}>
        <Show when={p()} fallback={<div class="pdp"><div class="pdp-gallery"><div class="pdp-main sk" /></div><div class="pdp-buy"><span class="sk line" style={{ width: "30%" }} /><span class="sk line tall" style={{ width: "80%" }} /><span class="sk line" style={{ width: "25%" }} /></div></div>}>
          {(prod) => {
            const promo = () => prod().currentPrice.cents < prod().price.cents;
            return <>
              <nav class="crumbs" aria-label="Fil d'Ariane"><a href="/">Accueil</a> / <a href={`/montres/${cat()?.id ?? ""}`}>{categoryLabel(prod().category)}</a> / <span>{prod().name}</span></nav>
              <div class="pdp">
                <div class="pdp-gallery">
                  <div class="thumbs" role="tablist" aria-label="Vues de la montre">
                    <For each={VIEWS}>{([v, label]) =>
                      <button role="tab" aria-selected={view() === v} class={view() === v ? "on" : ""} onClick={() => setView(v)} title={label} aria-label={label}>
                        <WatchVisual p={prod()} view={v} />
                      </button>}</For>
                  </div>
                  <div class="pdp-main"><WatchVisual p={prod()} view={view()} eager /></div>
                </div>

                <div class="pdp-buy">
                  <span class="eyebrow">{prod().brand}{prod().collectionName ? ` · ${prod().collectionName}` : ""}</span>
                  <h1>{prod().name}</h1>
                  <div class="pdp-price">
                    <b>{euros(prod().currentPrice.cents)}</b>
                    <Show when={promo()}><s title="Prix avant remise">{euros(prod().price.cents)}</s><span class="flag inline">−{Math.round(100 * (1 - prod().currentPrice.cents / prod().price.cents))} %</span></Show>
                  </div>
                  <p class="muted small">Taxes incluses · Livraison offerte</p>
                  <p class={`stock ${stockLabel().cls}`} title="Disponibilité calculée en direct sur tous nos entrepôts"><span class="dot" />{stockLabel().text}</p>

                  <div class="buy-row">
                    <div class="qty big" role="group" aria-label="Quantité">
                      <button onClick={() => setQty(Math.max(1, qty() - 1))} disabled={qty() <= 1} aria-label="Diminuer la quantité" title="Diminuer la quantité"><Icon d={I.minus} size={16} /></button>
                      <span aria-live="polite">{qty()}</span>
                      <button onClick={() => setQty(Math.min(10, Math.min(prod().available ?? 10, qty() + 1)))} disabled={qty() >= Math.min(10, prod().available ?? 10)} aria-label="Augmenter la quantité" title="Augmenter la quantité"><Icon d={I.plus} size={16} /></button>
                    </div>
                    <button class="btn block" disabled={(prod().available ?? 0) <= 0}
                      onClick={() => { store.add(prod(), qty()); store.notify(`${prod().name} ajoutée au panier`); }}
                      title={(prod().available ?? 0) <= 0 ? "Cette montre est en rupture de stock" : "Ajouter cette montre au panier"}>
                      {(prod().available ?? 0) <= 0 ? "Indisponible" : "Ajouter au panier"}
                    </button>
                  </div>

                  <ul class="assurances">
                    <li title="Livraison gratuite, expédition sous 48 h"><Icon d={I.truck} size={18} />Livraison offerte sous 2 à 4 jours ouvrés</li>
                    <li title="Retour gratuit sous 30 jours"><Icon d={I.back} size={18} />Retours gratuits sous 30 jours</li>
                    <li title="Votre numéro de carte n'est jamais conservé"><Icon d={I.shield} size={18} />Paiement sécurisé</li>
                  </ul>

                  <div class="accs">
                    <Accordion title="Description" open><p>{prod().description ?? "Une montre de notre sélection."}</p></Accordion>
                    <Accordion title="Caractéristiques">
                      <dl class="specs">
                        <div><dt>Référence</dt><dd>{prod().productId}</dd></div>
                        <div><dt>Catégorie</dt><dd>{categoryLabel(prod().category)}</dd></div>
                        <Show when={prod().gender}><div><dt>Pour</dt><dd>{({ HOMME: "Homme", FEMME: "Femme", MIXTE: "Mixte" } as Record<string, string>)[prod().gender!] ?? prod().gender}</dd></div></Show>
                        <For each={attrList(prod().attributes)}>{(a) => <div><dt>{a.label}</dt><dd>{a.value}</dd></div>}</For>
                      </dl>
                    </Accordion>
                    <Accordion title="Livraison et retours">
                      <p>Livraison offerte en France métropolitaine, expédiée sous 48 h depuis l'entrepôt le plus proche disposant du stock.
                        Retours gratuits sous 30 jours dans l'emballage d'origine ; le remboursement intervient sous 5 jours après réception.</p>
                    </Accordion>
                    <Accordion title="Entretien">
                      <p>Essuyez la montre avec un chiffon doux et sec. Évitez les chocs et les champs magnétiques forts. Une révision tous les
                        4 à 5 ans est conseillée pour un mouvement automatique.</p>
                    </Accordion>
                  </div>
                </div>
              </div>

              <div class="section">
                <h2 class="section-title">Vous aimerez aussi</h2>
                <div class="grid">
                  <Show when={!related.loading} fallback={<CardSkeletons n={4} />}>
                    <For each={related()?.items.filter((x) => x.productId !== prod().productId).slice(0, 4)}>{(x) => <ProductCard p={x} />}</For>
                  </Show>
                </div>
              </div>
            </>;
          }}
        </Show>
      </Show>
    </section>
  );
}
