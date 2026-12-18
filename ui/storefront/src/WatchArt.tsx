/*
 * Visuel d'une montre : photo du catalogue (images[].url, rôle MAIN ou DIAL, servie par MinIO) si elle se charge,
 * sinon illustration SVG générée (Classic pour automatiques et quartz, Smart pour les connectées, Strap pour les
 * bracelets), aux couleurs tirées de la référence produit (même référence = même dessin).
 * WatchVisual(p, view?, eager?) : view "main" ou "dial" (galerie de la fiche) ; eager pour l'image principale.
 * Utilisé par ProductCard, App (panier), pages Home, Product et Checkout. Aucun appel réseau autre que l'image.
 */
import { createSignal, For, Show } from "solid-js";
import type { Product } from "./api";

// Illustration vectorielle d'une montre, propre à chaque modèle (couleurs tirées de sa référence).
// Utilisée quand la photo du catalogue (MinIO) est absente ; « view » donne les vues de la galerie.
const DIALS = ["#1d2b4f", "#0f1115", "#f3efe6", "#1f4d3f", "#c9b48a", "#2f5f8f", "#5b1f2a", "#d9dde2"];
const CASES = [["#e9ecef", "#9aa1a8"], ["#e8d3a2", "#a8874b"], ["#3a3d42", "#16181b"]];
const STRAPS = ["#5a3a24", "#121212", "#c7ccd1", "#2b3a55", "#7a5230"];

const seed = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);

function look(p: Pick<Product, "productId" | "category">) {
  const h = seed(p.productId);
  const dial = DIALS[h % DIALS.length]!, light = ["#f3efe6", "#c9b48a", "#d9dde2"].includes(dial);
  return { dial, light, kase: CASES[(h >> 3) % CASES.length]!, strap: STRAPS[(h >> 5) % STRAPS.length]!, steel: (h >> 7) % 3 === 0 };
}

function Classic(props: { p: Pick<Product, "productId" | "category">; view: string }) {
  const l = look(props.p);
  const ink = l.light ? "#1b1b1b" : "#f5f2ea";
  const zoom = props.view === "dial";
  return (
    <svg viewBox={zoom ? "110 110 180 180" : "0 0 400 400"} class="art" aria-hidden="true">
      <defs>
        <radialGradient id={`d${props.p.productId}`} cx="40%" cy="35%" r="75%">
          <stop offset="0" stop-color={l.dial} stop-opacity=".82" /><stop offset="1" stop-color={l.dial} />
        </radialGradient>
        <linearGradient id={`c${props.p.productId}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stop-color={l.kase[0]} /><stop offset="1" stop-color={l.kase[1]} />
        </linearGradient>
      </defs>
      {/* bracelet */}
      <Show when={l.steel} fallback={<>
        <rect x="158" y="10" width="84" height="120" rx="14" fill={l.strap} />
        <rect x="158" y="270" width="84" height="120" rx="14" fill={l.strap} />
        <For each={[40, 70, 330, 360]}>{(y) => <line x1="166" x2="234" y1={y} y2={y} stroke="#000" stroke-opacity=".12" />}</For>
      </>}>
        <For each={[0, 1, 2, 3, 4, 5, 6, 7]}>{(i) => <>
          <rect x="160" y={14 + i * 15} width="80" height="13" rx="3" fill={`url(#c${props.p.productId})`} />
          <rect x="160" y={276 + i * 15} width="80" height="13" rx="3" fill={`url(#c${props.p.productId})`} />
        </>}</For>
      </Show>
      {/* boîtier, couronne, cadran */}
      <rect x="292" y="188" width="18" height="24" rx="4" fill={`url(#c${props.p.productId})`} />
      <circle cx="200" cy="200" r="104" fill={`url(#c${props.p.productId})`} />
      <circle cx="200" cy="200" r="90" fill={`url(#d${props.p.productId})`} />
      <For each={Array.from({ length: 12 }, (_, i) => i)}>{(i) => {
        const a = (i * Math.PI) / 6, r1 = i % 3 === 0 ? 70 : 76;
        return <line x1={200 + r1 * Math.sin(a)} y1={200 - r1 * Math.cos(a)} x2={200 + 84 * Math.sin(a)} y2={200 - 84 * Math.cos(a)}
          stroke={ink} stroke-width={i % 3 === 0 ? 4 : 2} stroke-linecap="round" />;
      }}</For>
      <text x="200" y="150" text-anchor="middle" fill={ink} font-family="Cormorant Garamond, serif" font-size="13" letter-spacing="3">WATCHSTORE</text>
      <Show when={props.p.category === "AUTOMATIQUE"}>
        <text x="200" y="258" text-anchor="middle" fill={ink} opacity=".7" font-family="DM Sans, sans-serif" font-size="8" letter-spacing="2">AUTOMATIC</text>
      </Show>
      <line x1="200" y1="200" x2="200" y2="146" stroke={ink} stroke-width="5" stroke-linecap="round" transform="rotate(-50 200 200)" />
      <line x1="200" y1="200" x2="200" y2="128" stroke={ink} stroke-width="3.5" stroke-linecap="round" transform="rotate(62 200 200)" />
      <line x1="200" y1="214" x2="200" y2="124" stroke="#c0392b" stroke-width="1.5" transform="rotate(160 200 200)" />
      <circle cx="200" cy="200" r="5" fill={ink} />
      <circle cx="200" cy="200" r="90" fill="none" stroke="#fff" stroke-opacity=".08" stroke-width="10" />
    </svg>
  );
}

function Smart(props: { p: Pick<Product, "productId" | "category"> }) {
  const l = look(props.p);
  return (
    <svg viewBox="0 0 400 400" class="art" aria-hidden="true">
      <rect x="150" y="10" width="100" height="120" rx="18" fill={l.strap} />
      <rect x="150" y="270" width="100" height="120" rx="18" fill={l.strap} />
      <rect x="118" y="100" width="164" height="200" rx="44" fill={l.kase[1]} />
      <rect x="128" y="110" width="144" height="180" rx="36" fill="#07090b" />
      <rect x="284" y="160" width="10" height="34" rx="5" fill={l.kase[0]} />
      <text x="200" y="196" text-anchor="middle" fill="#fff" font-family="DM Sans, sans-serif" font-size="44" font-weight="600">10:09</text>
      <circle cx="166" cy="236" r="16" fill="none" stroke="#10b981" stroke-width="5" stroke-dasharray="70 31" />
      <circle cx="234" cy="236" r="16" fill="none" stroke="#f59e0b" stroke-width="5" stroke-dasharray="48 53" />
    </svg>
  );
}

function Strap(props: { p: Pick<Product, "productId" | "category"> }) {
  const l = look(props.p);
  return (
    <svg viewBox="0 0 400 400" class="art" aria-hidden="true">
      <path d="M90 120 Q200 60 310 120 L300 160 Q200 110 100 160 Z" fill={l.strap} />
      <path d="M100 250 Q200 300 300 250 L310 290 Q200 350 90 290 Z" fill={l.strap} />
      <rect x="176" y="96" width="48" height="30" rx="6" fill="none" stroke={l.kase[1]} stroke-width="6" />
      <For each={[150, 175, 200, 225, 250]}>{(x) => <circle cx={x} cy="296" r="4" fill="#000" fill-opacity=".25" />}</For>
    </svg>
  );
}

/** Photo du catalogue si elle se charge, sinon l'illustration. */
export function WatchVisual(props: { p: Product; view?: string; eager?: boolean }) {
  const [failed, setFailed] = createSignal(false);
  const img = () => props.p.images?.find((i) => i.role === (props.view === "dial" ? "DIAL" : "MAIN")) ?? (props.view ? undefined : props.p.images?.[0]);
  return (
    <Show when={img() && !failed()} fallback={
      props.p.category === "CONNECTEE" ? <Smart p={props.p} /> : props.p.category === "BRACELET" ? <Strap p={props.p} /> : <Classic p={props.p} view={props.view ?? "main"} />
    }>
      <img src={img()!.url} alt={img()!.alt ?? `${props.p.brand} ${props.p.name}`} loading={props.eager ? "eager" : "lazy"} onError={() => setFailed(true)} />
    </Show>
  );
}
