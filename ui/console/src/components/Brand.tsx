/*
 * Identité visuelle de la console (aucun appel réseau).
 * Logo : montre stylisée en SVG sur un carré dégradé émeraude (#10b981 -> #047857), même dessin que public/favicon.svg ;
 * chaque instance reçoit un identifiant de dégradé unique (logo-g0, logo-g1...) pour éviter les collisions dans le DOM.
 * ThemeButton : bouton soleil / lune qui appelle toggleTheme() de lib/theme.ts (bascule <html data-theme> et mémorise
 * le choix dans localStorage, clé watchstore.theme) ; libellé accessible et infobulle data-tip.
 * Utilisé par App.tsx (barre latérale et en-tête) et pages/Login.tsx (carte de connexion, bouton en haut à droite).
 */
import { theme, toggleTheme } from "../lib/theme";

const SUN = "M12 3v2M12 19v2M5 5l1.4 1.4M17.6 17.6 19 19M3 12h2M19 12h2M5 19l1.4-1.4M17.6 6.4 19 5M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z";
const MOON = "M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10z";
let uid = 0;

/** Logo : montre stylisée (boîtier, bracelet, couronne, aiguilles) sur un carré émeraude. Même dessin que public/favicon.svg. */
export const Logo = (props: { size?: number }) => {
  const id = `logo-g${uid++}`;
  return (
    <svg width={props.size ?? 30} height={props.size ?? 30} viewBox="0 0 64 64" role="img" aria-label="WatchStore">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stop-color="#10b981" />
          <stop offset="1" stop-color="#047857" />
        </linearGradient>
      </defs>
      <rect x="4" y="4" width="56" height="56" rx="16" fill={`url(#${id})`} />
      <rect x="25" y="9" width="14" height="7" rx="2" fill="#fff" opacity=".55" />
      <rect x="25" y="48" width="14" height="7" rx="2" fill="#fff" opacity=".55" />
      <rect x="47" y="29" width="5" height="6" rx="1.5" fill="#fff" />
      <circle cx="32" cy="32" r="15" fill="none" stroke="#fff" stroke-width="3.5" />
      <path d="M32 23v9l6 4" fill="none" stroke="#fff" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
  );
};

/** Bascule clair / sombre (en-tête, page de connexion). */
export function ThemeButton(props: { class?: string }) {
  const label = () => (theme() === "dark" ? "Passer en mode clair" : "Passer en mode sombre");
  return (
    <button class={`${props.class ?? "icon"} tip-below`} onClick={toggleTheme} aria-label={label()} data-tip={label()}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d={theme() === "dark" ? SUN : MOON} />
      </svg>
    </button>
  );
}
