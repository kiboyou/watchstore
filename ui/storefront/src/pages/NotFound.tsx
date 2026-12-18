/* Page 404 de la boutique (toute adresse inconnue) : au lieu d'une redirection muette vers l'accueil. */
import { A } from "@solidjs/router";

export default function NotFound() {
  return (
    <section class="section narrow center-col">
      <span class="eyebrow">Erreur 404</span>
      <h1>Cette page n'existe pas</h1>
      <p class="muted">Le lien est peut-être ancien, ou l'adresse contient une faute de frappe.</p>
      <div class="row-btns">
        <A href="/montres" class="btn">Voir les montres</A>
        <A href="/" class="btn ghost">Accueil</A>
      </div>
    </section>
  );
}
