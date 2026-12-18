/*
 * Thème clair / sombre : <html data-theme>, choix mémorisé (sinon préférence du système).
 * index.html pose l'attribut avant le premier rendu pour éviter un flash de la mauvaise couleur.
 * theme() : signal « light » | « dark » ; toggleTheme() : bascule, écrit data-theme et localStorage (clé watchstore.theme) ;
 * les couleurs elles-mêmes sont les variables CSS de styles.css (:root, :root[data-theme="dark"]).
 * stored(key, défaut) : petit état d'interface persistant (JSON dans localStorage, jamais bloquant si le stockage est
 * indisponible) ; utilisé par App.tsx : watchstore.sidebar.rail (menu replié), watchstore.sidebar.closed (sections
 * fermées), watchstore.alerts.seen (dernière lecture des notifications).
 * Utilisé par components/Brand.tsx (ThemeButton) et App.tsx. Aucun appel réseau.
 */
import { createSignal } from "solid-js";

type Theme = "light" | "dark";
const KEY = "watchstore.theme";

const initial = (): Theme => {
  const t = document.documentElement.dataset.theme;
  return t === "dark" || t === "light" ? t : matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
};

const [theme, setTheme] = createSignal<Theme>(initial());
export { theme };

export function toggleTheme() {
  const t: Theme = theme() === "dark" ? "light" : "dark";
  setTheme(t);
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem(KEY, t); } catch { /* stockage indisponible : réglage pour la session */ }
}

/** Petit état d'interface mémorisé (sidebar repliée, sections ouvertes) ; jamais bloquant. */
export function stored<T>(key: string, fallback: T) {
  let start = fallback;
  try { const v = localStorage.getItem(key); if (v != null) start = JSON.parse(v) as T; } catch { /* valeur par défaut */ }
  const [get, set] = createSignal<T>(start);
  const save = (v: T) => { set(() => v); try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* idem */ } };
  return [get, save] as const;
}
