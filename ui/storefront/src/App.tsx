/*
 * Composant racine de la boutique : routeur (@solidjs/router), mise en page commune et panier latéral.
 * Routes : / (Home, chargée d'emblée), /montres/:category? (Listing), /montre/:id (Product), /commande (Checkout),
 *   /confirmation/:ref (Confirmation), /compte (Account), /suivi (Track), /assistant (AssistantPage), sinon page 404 (NotFound) ; les autres pages sont chargées à la demande
 *   (lazy) ; toute autre adresse renvoie vers /.
 * Layout : bandeau, navigation par catégorie (format.ts CATEGORIES), recherche (-> /montres?q=...), accès compte,
 *   bouton panier avec compteur, pied de page, notification (store.toast), bulle de l'assistante (Assistant.tsx).
 * CartDrawer : lignes du panier (store.ts), quantité de 1 à 10, sous-total, accès au paiement (/commande).
 * Lit store.ts (panier, compte, tiroir) ; aucun appel réseau direct ici (les pages appellent api.ts).
 */
import { A, Route, Router, useLocation, useNavigate, type RouteSectionProps } from "@solidjs/router";
import { createEffect, createSignal, ErrorBoundary, For, lazy, Show } from "solid-js";
import { CATEGORIES, euros } from "./format";
import { store } from "./store";
import { I, Icon, Logo } from "./icons";
import { WatchVisual } from "./WatchArt";
import Home from "./pages/Home";
import { AssistantBubble } from "./Assistant";
import { AppCrash } from "./components/ErrorState";

const Listing = lazy(() => import("./pages/Listing"));
const ProductPage = lazy(() => import("./pages/Product"));
const Checkout = lazy(() => import("./pages/Checkout"));
const Confirmation = lazy(() => import("./pages/Confirmation"));
const Account = lazy(() => import("./pages/Account"));
const Track = lazy(() => import("./pages/Track"));
const AssistantPage = lazy(() => import("./pages/AssistantPage"));
const NotFound = lazy(() => import("./pages/NotFound"));

function CartDrawer() {
  const navigate = useNavigate();
  return (
    <Show when={store.drawer()}>
      <div class="scrim" onClick={() => store.setDrawer(false)} />
      <aside class="drawer" role="dialog" aria-modal="true" aria-label="Votre panier">
        <header><h2>Votre panier <small>({store.count()})</small></h2>
          <button class="iconbtn" onClick={() => store.setDrawer(false)} aria-label="Fermer le panier" title="Fermer le panier"><Icon d={I.close} /></button></header>
        <Show when={store.cart().length} fallback={<div class="drawer-empty"><p>Votre panier est vide.</p>
          <button class="btn" onClick={() => { store.setDrawer(false); navigate("/montres"); }}>Découvrir les montres</button></div>}>
          <ul class="lines">
            <For each={store.cart()}>{(l) =>
              <li>
                <A href={`/montre/${l.productId}`} class="thumb" onClick={() => store.setDrawer(false)} title={`Voir ${l.name}`}>
                  <WatchVisual p={{ productId: l.productId, category: l.category, images: [] } as never} /></A>
                <div class="line-info">
                  <span class="eyebrow">{l.brand}</span>
                  <b>{l.name}</b>
                  <div class="qty" role="group" aria-label={`Quantité de ${l.name}`}>
                    <button onClick={() => store.setQty(l.productId, l.quantity - 1)} disabled={l.quantity <= 1} aria-label="Retirer un exemplaire" title="Retirer un exemplaire"><Icon d={I.minus} size={14} /></button>
                    <span aria-live="polite">{l.quantity}</span>
                    <button onClick={() => store.setQty(l.productId, l.quantity + 1)} disabled={l.quantity >= 10} aria-label="Ajouter un exemplaire" title="Ajouter un exemplaire (10 maximum)"><Icon d={I.plus} size={14} /></button>
                  </div>
                </div>
                <div class="line-end">
                  <b>{euros(l.unit_cents * l.quantity)}</b>
                  <button class="link" onClick={() => store.remove(l.productId)} title="Retirer cette montre du panier">Retirer</button>
                </div>
              </li>}</For>
          </ul>
          <footer>
            <div class="sum"><span>Sous-total</span><b>{euros(store.total())}</b></div>
            <p class="muted small">Livraison offerte. Taxes incluses.</p>
            <button class="btn block" onClick={() => { store.setDrawer(false); navigate("/commande"); }} title="Passer au paiement sécurisé">Commander</button>
            <button class="btn ghost block" onClick={() => store.setDrawer(false)}>Continuer mes achats</button>
          </footer>
        </Show>
      </aside>
    </Show>
  );
}

function Layout(props: RouteSectionProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const [menu, setMenu] = createSignal(false);
  const [search, setSearch] = createSignal(false);
  createEffect(() => { location.pathname; setMenu(false); setSearch(false); window.scrollTo({ top: 0 }); });
  return (
    <>
      <div class="announce">Livraison offerte et retours sous 30 jours · Paiement sécurisé</div>
      <header class="site-head">
        <div class="head-row">
          <button class="iconbtn only-mobile" onClick={() => setMenu(!menu())} aria-expanded={menu()} aria-label="Menu" title="Menu"><Icon d={menu() ? I.close : I.menu} /></button>
          <nav class={`main-nav ${menu() ? "open" : ""}`} aria-label="Catégories">
            <A href="/montres" end activeClass="on">Toutes les montres</A>
            <For each={CATEGORIES}>{(c) => <A href={`/montres/${c.id}`} activeClass="on" title={c.blurb}>{c.label}</A>}</For>
          </nav>
          <A href="/" class="logo" title="WatchStore, accueil"><Logo /><span>WatchStore</span></A>
          <div class="head-actions">
            <button class="iconbtn" onClick={() => setSearch(!search())} aria-label="Rechercher" title="Rechercher une montre"><Icon d={I.search} /></button>
            <A href="/compte" class="iconbtn" aria-label="Mon compte" title={store.account() ? `Mon compte (${store.account()!.first_name})` : "Se connecter ou créer un compte"}><Icon d={I.user} /></A>
            <button class="iconbtn bag" onClick={() => store.setDrawer(true)} aria-label={`Panier, ${store.count()} article(s)`} title="Voir le panier">
              <Icon d={I.bag} /><Show when={store.count()}><span class="badge">{store.count()}</span></Show>
            </button>
          </div>
        </div>
        <Show when={search()}>
          <form class="searchbar" onSubmit={(e) => { e.preventDefault(); const q = new FormData(e.currentTarget).get("q"); navigate(`/montres?q=${encodeURIComponent(String(q ?? ""))}`); }}>
            <Icon d={I.search} size={18} />
            <input name="q" placeholder="Rechercher : automatique, acier, chronographe…" aria-label="Rechercher une montre" title="Recherche dans le nom, la marque et la description" ref={(el) => setTimeout(() => el.focus())} />
            <button class="link" type="submit">Rechercher</button>
          </form>
        </Show>
      </header>
      <main><ErrorBoundary fallback={(err, reset) => <AppCrash error={err} reset={reset} />}>{props.children}</ErrorBoundary></main>
      <footer class="site-foot">
        <div class="foot-grid">
          <div><A href="/" class="logo"><Logo /><span>WatchStore</span></A><p class="muted">Horloger en ligne. Des montres choisies pour durer.</p></div>
          <div><h4>Boutique</h4><For each={CATEGORIES}>{(c) => <A href={`/montres/${c.id}`}>{c.label}</A>}</For></div>
          <div><h4>Service client</h4><A href="/suivi" title="Suivre une commande avec votre e-mail et sa référence">Suivre ma commande</A><A href="/compte">Mon compte</A><A href="/assistant" title="Posez vos questions à l'assistante">Assistante en ligne</A></div>
          <div><h4>Nos engagements</h4><span>Livraison offerte</span><span>Retours sous 30 jours</span><span>Paiement sécurisé</span></div>
        </div>
        <p class="copy">© {new Date().getFullYear()} WatchStore · Site de démonstration : aucun paiement réel n'est encaissé.</p>
      </footer>
      <CartDrawer />
      <AssistantBubble />
      <Show when={store.toast()}><div class="toast" role="status">{store.toast()}</div></Show>
    </>
  );
}

export function App() {
  return (
    <Router root={Layout}>
      <Route path="/" component={Home} />
      <Route path="/montres/:category?" component={Listing} />
      <Route path="/montre/:id" component={ProductPage} />
      <Route path="/commande" component={Checkout} />
      <Route path="/confirmation/:ref" component={Confirmation} />
      <Route path="/compte" component={Account} />
      <Route path="/suivi" component={Track} />
      <Route path="/assistant" component={AssistantPage} />
      <Route path="*" component={NotFound} />
    </Router>
  );
}
