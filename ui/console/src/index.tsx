/*
 * Point d'entrée JavaScript de la console (chargé par index.html).
 * Importe les feuilles de style globales (styles.css puis layout.css, dans cet ordre) et monte le composant racine
 * App dans l'élément #root, puis lance startAutoTitles() (lib/autotitle.ts : infobulle title par défaut).
 * Aucun état ni appel réseau ici : routage, session et pages sont dans App.tsx.
 */
import { render } from "solid-js/web";
import { App } from "./App";
import "./styles.css";
import "./layout.css";
import { startAutoTitles } from "./lib/autotitle";

render(() => <App />, document.getElementById("root")!);
startAutoTitles();
