/*
 * Génération des types TypeScript depuis les contrats OpenAPI (contract-first côté front).
 * Entrées : ../../contracts/openapi/<service>.v1.yaml pour orders, inventory, payments, auth, dashboard et logs.
 * Sorties : src/api/generated/<service>.ts (chacun exporte `paths`) ; dossier ignoré par git, recréé à chaque build.
 * Lancé par `npm run gen:api`, donc par `npm run build` (job CI « front » et image docker/images/frontend).
 * Outil : openapi-typescript via npx, à exécuter depuis frontend/ (chemins relatifs).
 * Un changement de contrat casse la compilation du front (tsc --noEmit) si le code ne suit pas.
 * Le catalogue (GraphQL) n'est pas concerné : ses requêtes sont écrites à la main (src/api/client.ts, gql()).
 */
import { execSync } from "node:child_process";
const services = ["orders", "inventory", "payments", "auth", "dashboard", "logs"];
for (const s of services) {
  execSync(`npx openapi-typescript ../../contracts/openapi/${s}.v1.yaml -o src/api/generated/${s}.ts`, { stdio: "inherit" });
}
