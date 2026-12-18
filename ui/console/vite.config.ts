/*
 * Configuration Vite : serveur de développement et build de production de la console.
 * Plugin vite-plugin-solid : compile le JSX SolidJS (jsxImportSource solid-js dans tsconfig.json).
 * Dev : `npm run dev` sur http://localhost:5173 ; le proxy envoie /v1 vers la gateway Traefik (localhost:8080),
 * même chemin qu'en production, donc ni CORS ni URL d'API à configurer (la pile doit tourner : make up).
 * Build : `vite build` (cible es2022) produit dist/, copié dans l'image Nginx (ui/console/Dockerfile).
 * Limite : /tools.json (page Outils) n'est servi que par le Nginx de l'image, pas par Vite en développement.
 * Tests : `npm test` (vitest run) en environnement Node ; vite-plugin-solid choisirait sinon jsdom, qui n'est pas une
 * dépendance du projet (les tests actuels, src/lib/*.test.ts, n'ont pas besoin de DOM).
 */
/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import solid from "vite-plugin-solid";

export default defineConfig({
  plugins: [solid()],
  // En développement, les appels /v1 passent par la gateway Traefik (même chemin qu'en production)
  server: { port: 5173, proxy: { "/v1": "http://localhost:8080" } },
  build: { target: "es2022" },
  test: { environment: "node" },
});
