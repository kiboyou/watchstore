/*
 * Affichage conditionnel selon le rôle de la session (hasRole de lib/auth.ts).
 * Entrées : rôles autorisés, enfants, fallback optionnel. Sortie : les enfants si la session a l'un des rôles.
 * Confort d'affichage seulement : chaque API revérifie le jeton et répond 403 (FORBIDDEN en GraphQL).
 * Utilisé par Catalog (boutons d'édition) et Overview (cartes réservées).
 */
import { type JSX, Show } from "solid-js";
import { hasRole, type Role } from "../lib/auth";

/** Masque ce que le rôle ne peut pas utiliser. Confort d'affichage seulement : l'API contrôle toujours (403). */
export function RoleGuard(props: { roles: Role[]; children: JSX.Element; fallback?: JSX.Element }) {
  return <Show when={hasRole(...props.roles)} fallback={props.fallback}>{props.children}</Show>;
}
