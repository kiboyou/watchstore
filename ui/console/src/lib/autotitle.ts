/*
 * Infobulle par défaut : tout élément interactif ou en-tête sans title ni data-tip reçoit un title,
 * pris dans son aria-label, son placeholder, le libellé de son champ ou son texte. Les explications
 * métier restent écrites à la main (data-tip, <Hint>) ; ceci garantit seulement qu'aucun élément n'est muet.
 * Cibles (SELECTOR) : boutons, liens, champs, listes, en-têtes de tableau, onglets, pastilles, badges, puces de rôle.
 * Un texte de plus de 120 caractères n'est pas recopié. Aucun appel réseau ; ne touche qu'à l'attribut title.
 * startAutoTitles() : appelé une fois par src/index.tsx après le rendu ; passe sur tout le document puis, via un
 * MutationObserver regroupé par requestAnimationFrame, sur chaque contenu ajouté (changement de page, listes rechargées).
 */
const SELECTOR = "button, a[href], input, select, textarea, th, [role=tab], .pill, .pill-status, .tag, .status, .badge, .rolechip";

function labelOf(el: HTMLElement): string {
  const aria = el.getAttribute("aria-label");
  if (aria) return aria;
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
    if (el.placeholder) return el.placeholder;
    const lbl = el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : el.closest("label");
    if (lbl?.textContent) return lbl.textContent.trim();
  }
  if (el instanceof HTMLSelectElement) {
    const lbl = el.closest("label")?.querySelector(".sr-only")?.textContent ?? el.getAttribute("name");
    return lbl ? `Choisir : ${lbl}` : el.selectedOptions[0]?.textContent ?? "";
  }
  return (el.textContent ?? "").replace(/\s+/g, " ").trim();
}

function fill(root: ParentNode) {
  root.querySelectorAll<HTMLElement>(SELECTOR).forEach((el) => {
    if (el.title || el.dataset.tip || el.closest("[data-tip]") === el) return;
    const t = labelOf(el);
    if (t && t.length <= 120) el.title = t;
  });
}

export function startAutoTitles() {
  fill(document);
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; fill(document); });
  }).observe(document.body, { childList: true, subtree: true });
}
