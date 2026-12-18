/*
 * Badge d'âge des données temps réel (« données d'il y a N s »).
 * Entrée : seconds = data_freshness_seconds renvoyé par GET /v1/dashboard/summary (null -> « aucune donnée »).
 * Règle : au-delà de 120 s le badge passe en avertissement : si la chaîne Kafka / Spark s'arrête,
 * l'utilisateur le voit au lieu de lire des chiffres figés. Utilisé par la Vue d'ensemble.
 */
import { Show } from "solid-js";

/** Affiche l'âge des données : si le flux s'arrête, l'utilisateur le voit au lieu de lire des chiffres figés. */
export function Freshness(props: { seconds: number | null | undefined }) {
  return (
    <Show when={props.seconds != null} fallback={<span class="badge muted">aucune donnée</span>}>
      <span class={`badge ${props.seconds! > 120 ? "warn" : "ok"}`}>données d'il y a {props.seconds} s</span>
    </Show>
  );
}
