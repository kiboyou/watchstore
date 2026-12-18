/*
 * Point d'entrée JavaScript de la boutique (chargé par index.html).
 * Importe la feuille de style globale (styles.css) et monte le composant racine App dans l'élément #root.
 * Aucun état ni appel réseau ici : routes et mise en page dans App.tsx, état partagé dans store.ts.
 */
import { render } from "solid-js/web";
import { App } from "./App";
import "./styles.css";

render(() => <App />, document.getElementById("root")!);
