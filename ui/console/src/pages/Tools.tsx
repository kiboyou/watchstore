/*
 * Onglet « Outils » (route /outils, rôle admin) : les consoles de la plateforme, leur état et un lien direct.
 * Entrée : GET /tools.json, servi par le Nginx du front (ui/console/nginx.conf) à partir des ports du .env :
 * la page suit les changements de ports sans rebuild. Ce n'est pas une route /v1 (aucun jeton envoyé).
 * Disponibilité : requête fetch « no-cors » vers chaque console (délai 4 s), relancée toutes les 15 s.
 * Consoles : Swagger, Traefik, pgAdmin, Mongo Express, MinIO (socle), Spark Streaming (profil stream), Grafana et Jaeger (profil obs).
 * Les identifiants affichés sont des NOMS de variables du .env, jamais leurs valeurs.
 */
import { createResource, For, onCleanup, onMount, Show } from "solid-js";
import { Hint } from "../components/Loader";

type Ports = Record<string, string>;
type Tool = { key: string; name: string; what: string; profile: string; path?: string; login?: string };

// Ports lus dans /tools.json (rempli par nginx depuis le .env) : la page suit les changements de ports sans rebuild
const TOOLS: Tool[] = [
  { key: "swagger", name: "Swagger · toutes les API", what: "Les contrats REST de chaque service, regroupés, et l'API GraphQL du catalogue. On peut appeler les routes avec un jeton.", profile: "socle" },
  { key: "traefik", name: "Traefik", what: "La gateway : routes déclarées, services derrière, middlewares (limite de débit, vérification du jeton).", profile: "socle", path: "/dashboard/" },
  { key: "pgadmin", name: "pgAdmin", what: "La base PostgreSQL : un schéma par service (orders, inventory, payments, auth, logs) et analytics.", profile: "socle", login: "PGADMIN_EMAIL / PGADMIN_PASSWORD du .env" },
  { key: "mongo_express", name: "Mongo Express", what: "Le catalogue dans MongoDB (base catalog, collection products).", profile: "socle", login: "MONGO_EXPRESS_USER / MONGO_EXPRESS_PASSWORD du .env" },
  { key: "minio", name: "MinIO (Silo)", what: "Le stockage objet : images produits, data lake Delta (raw → consumption), checkpoints Spark, sauvegardes.", profile: "socle", login: "MINIO_ROOT_USER / MINIO_ROOT_PASSWORD du .env" },
  { key: "spark", name: "Spark Streaming", what: "Interface du driver Spark des 7 jobs temps réel (KPI, alertes, pic de commandes, fraude) : onglet Structured Streaming, débit, durée des micro-lots, watermarks.", profile: "stream" },
  { key: "grafana", name: "Grafana", what: "Tableaux de bord techniques : métriques Prometheus, logs Loki, traces.", profile: "obs" },
  { key: "jaeger", name: "Jaeger", what: "Les traces de bout en bout : une requête suivie à travers la gateway et chaque service.", profile: "obs" },
];

/** Onglet Outils : les consoles de la plateforme, leur état et un lien direct (nouvel onglet). */
export default function Tools() {
  const [ports] = createResource(async () => (await fetch("/tools.json")).json() as Promise<Ports>);
  const url = (t: Tool) => `${location.protocol}//${location.hostname}:${ports()?.[t.key]}${t.path ?? "/"}`;
  // Joignable ou non : une requête « no-cors » aboutit si le port répond, échoue s'il est fermé
  const [status, { refetch }] = createResource(ports, async (p) => {
    const out: Record<string, boolean> = {};
    await Promise.all(TOOLS.map(async (t) => {
      if (!p[t.key]) { out[t.key] = false; return; }
      try { await fetch(url(t), { mode: "no-cors", cache: "no-store", signal: AbortSignal.timeout(4000) }); out[t.key] = true; }
      catch { out[t.key] = false; }
    }));
    return out;
  });
  onMount(() => { const t = setInterval(refetch, 15_000); onCleanup(() => clearInterval(t)); });
  const up = () => TOOLS.filter((t) => status()?.[t.key]).length;

  return (
    <section>
      <header class="pagehead">
        <div>
          <h2>Outils <Hint text="Les consoles techniques de la plateforme, en un clic. Un outil grisé dépend d'un profil Docker non lancé." below /></h2>
          <p>Les consoles techniques de la plateforme. Chaque lien s'ouvre dans un nouvel onglet.</p>
          <span class="updated">{status() ? `${up()} / ${TOOLS.length} en ligne` : "vérification…"}</span>
        </div>
      </header>
      <div class="tools">
        <For each={TOOLS}>{(t) => {
          const online = () => status()?.[t.key];
          return (
            <article class={`card tool ${online() === false ? "off" : ""}`}>
              <header>
                <span class={`state ${online() == null ? "" : online() ? "on" : "off"}`}>{online() == null ? "…" : online() ? "en ligne" : "arrêté"}</span>
                <span class="tag">{t.profile === "socle" ? "socle" : `profil ${t.profile}`}</span>
              </header>
              <h3>{t.name}</h3>
              <p>{t.what}</p>
              <Show when={t.login}><small class="login">Identifiants : {t.login}</small></Show>
              <footer>
                <code>{ports() ? `localhost:${ports()![t.key]}` : ""}</code>
                <Show when={online()} fallback={<span class="hint">{t.profile === "socle" ? "lancer : make up" : `lancer : make up-${t.profile}`}</span>}>
                  <a class="open" href={url(t)} target="_blank" rel="noopener noreferrer">Ouvrir ↗</a>
                </Show>
              </footer>
            </article>
          );
        }}</For>
      </div>
    </section>
  );
}
