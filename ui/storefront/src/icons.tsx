/*
 * Icônes au trait (24 px) et logo, partagés par toutes les pages.
 * Icon : un <svg> à un seul tracé (props.d), couleur héritée (currentColor), masqué aux lecteurs d'écran.
 * I : tracés disponibles (search, user, bag, close, menu, truck, shield, back, plus, minus ; pour l'assistant : chat,
 *   send, stop, spark, expand, trash).
 * Logo : cadran stylisé (fond sombre, aiguilles émeraude) ; même dessin que public/favicon.svg, aux couleurs
 *   inversées (le favicon a un fond dégradé émeraude et des aiguilles blanches). Aucun appel réseau.
 */
export const Icon = (props: { d: string; size?: number }) => (
  <svg width={props.size ?? 22} height={props.size ?? 22} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={props.d} /></svg>
);
export const I = {
  search: "M11 4.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM16 16l4.5 4.5",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0",
  bag: "M5 8h14l-1 13H6zM9 8V6a3 3 0 0 1 6 0v2",
  close: "M6 6l12 12M18 6 6 18",
  menu: "M4 7h16M4 12h16M4 17h16",
  truck: "M3 6h11v10H3zM14 9h4l3 3v4h-7M7 18a2 2 0 1 0 0-.01M17 18a2 2 0 1 0 0-.01",
  shield: "M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z",
  back: "M3 12a9 9 0 1 0 3-6.7M3 4v5h5",
  plus: "M12 5v14M5 12h14", minus: "M5 12h14",
  chat: "M4 5h16v11H9l-5 4zM8 9.5h8M8 12.5h5",
  send: "M4 12 20 4l-6 16-3-7zM11 13l9-9",
  stop: "M7 7h10v10H7z",
  spark: "M12 3v4M12 17v4M3 12h4M17 12h4M6.5 6.5l2.5 2.5M15 15l2.5 2.5M6.5 17.5 9 15M15 9l2.5-2.5",
  expand: "M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  alert: "M12 3 2 20h20zM12 10v4M12 17v.01",
  check: "M5 12.5l4.5 4.5L19 7",
  card: "M3 6h18v12H3zM3 10h18M7 15h4",
};

export const Logo = () => (
  <svg width="30" height="30" viewBox="0 0 64 64" aria-hidden="true">
    <rect x="4" y="4" width="56" height="56" rx="16" fill="#0f1115" />
    <rect x="25" y="9" width="14" height="7" rx="2" fill="#fff" opacity=".5" /><rect x="25" y="48" width="14" height="7" rx="2" fill="#fff" opacity=".5" />
    <rect x="47" y="29" width="5" height="6" rx="1.5" fill="#fff" />
    <circle cx="32" cy="32" r="15" fill="none" stroke="#fff" stroke-width="3.5" />
    <path d="M32 23v9l6 4" fill="none" stroke="#10b981" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" />
  </svg>
);
