/*
 * Configuration Vite de la boutique : serveur de développement et build de production (npm run build -> dist/).
 * Plugin vite-plugin-solid : compile le JSX SolidJS (jsxImportSource solid-js dans tsconfig.json) ; cible ES2022.
 * Dev : `npm run dev` sur http://localhost:5174 ; le proxy envoie /api vers http://localhost:<STOREFRONT_PORT>, c'est-à-dire
 * le conteneur storefront, dont le Nginx relaie à son tour /api vers le service shop. Il faut donc que la pile tourne
 * (make up). STOREFRONT_PORT est lu dans le .env de la racine (loadEnv, seules les variables STOREFRONT_*) ou dans
 * l'environnement du shell ; 8090 par défaut.
 * En production, ce fichier ne sert qu'au build de ui/storefront/Dockerfile (le proxy n'y sert pas).
 */
import { defineConfig, loadEnv } from "vite";
import solid from "vite-plugin-solid";

export default defineConfig(({ mode }) => {
  // Racine du dépôt = dossier parent de ui/storefront/ (npm run dev est lancé depuis ui/storefront/)
  const port = loadEnv(mode, "..", "STOREFRONT_").STOREFRONT_PORT || "8090";
  return {
    plugins: [solid()],
    // En développement, /api passe par le conteneur storefront (même chemin qu'en production)
    server: { port: 5174, proxy: { "/api": `http://localhost:${port}` } },
    build: { target: "es2022" },
  };
});
