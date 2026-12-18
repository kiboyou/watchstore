/*
 * Assistant de la boutique (chatbot RAG, services/assistant-service), servi sous /api/assistant par le Nginx de storefront.
 * État partagé (createRoot, un seul exemplaire) entre la bulle flottante et la page /assistant : la même conversation
 *   continue de l'une à l'autre ; mémorisée pour l'onglet (sessionStorage, clé watchstore.assistant), 30 messages au plus.
 * status : GET /api/assistant/status ; « off » si le service ne répond pas (profil assistant arrêté) : rien ne s'affiche ;
 *   « starting » tant que les modèles se téléchargent ou que l'index se construit (nouvel essai toutes les 15 s).
 * ask(question) : POST /api/assistant/chat, réponse en Server-Sent Events lue au fil de l'eau (fetch + ReadableStream) :
 *   sources (passages numérotés, renvois [n]), products (fiches de montres : photo, prix, stock, lien), token
 *   (morceaux de texte ajoutés au dernier message), done, error.
 *   Le cookie de session (HttpOnly) suit : l'assistant voit les commandes du client connecté. stop() interrompt.
 */
import { createRoot, createSignal } from "solid-js";
import type { Product } from "./api";

export type Source = { n: number; title: string; url: string | null; kind: "faq" | "product" };
export type Card = Product & { url: string };
export type Msg = { role: "user" | "assistant"; content: string; sources?: Source[]; products?: Card[]; error?: boolean; pending?: boolean };
type Status = "unknown" | "off" | "starting" | "ready";

const KEY = "watchstore.assistant";
const read = (): Msg[] => { try { return JSON.parse(sessionStorage.getItem(KEY) ?? "[]"); } catch { return []; } };

export const SUGGESTIONS = [
  "Quels sont les délais de livraison ?",
  "Une montre automatique à moins de 500 € ?",
  "Où en est ma commande ?",
  "Comment retourner une montre ?",
  "Quelle étanchéité pour nager ?",
  "Quelle garantie sur les montres ?",
];

export const assistant = createRoot(() => {
  const [messages, setMessages] = createSignal<Msg[]>(read());
  const [busy, setBusy] = createSignal(false);
  const [status, setStatus] = createSignal<Status>("unknown");
  const [open, setOpen] = createSignal(false);
  let ctrl: AbortController | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const save = (m: Msg[]) => { setMessages(m); try { sessionStorage.setItem(KEY, JSON.stringify(m.slice(-30))); } catch { /* mémoire seule */ } };
  const patchLast = (f: (m: Msg) => Msg) => { const all = messages().slice(); all[all.length - 1] = f(all[all.length - 1]!); save(all); };

  async function poll() {
    clearTimeout(timer);
    try {
      const r = await fetch("/api/assistant/status");
      if (!r.ok) throw new Error(String(r.status));
      const s = await r.json();
      setStatus(s.ready ? "ready" : "starting");
      if (!s.ready) timer = setTimeout(poll, 15000);
    } catch {
      setStatus("off");
      timer = setTimeout(poll, 60000);   // profil assistant lancé plus tard : la bulle apparaît d'elle-même
    }
  }

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy()) return;
    const history = messages().filter((m) => !m.error && !m.pending && m.content).slice(-6).map(({ role, content }) => ({ role, content }));
    save([...messages(), { role: "user", content: q }, { role: "assistant", content: "", pending: true }]);
    setBusy(true);
    ctrl = new AbortController();
    try {
      const r = await fetch("/api/assistant/chat", {
        method: "POST", credentials: "same-origin", signal: ctrl.signal,
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q.slice(0, 1000), history }),
      });
      if (!r.ok || !r.body) {
        const b = await r.json().catch(() => ({}));
        if (r.status === 503) void poll();
        throw new Error(b.message ?? "L'assistant ne répond pas pour le moment, réessayez dans un instant.");
      }
      const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += value;
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const block = buf.slice(0, i); buf = buf.slice(i + 2);
          const event = /^event: (.*)$/m.exec(block)?.[1];
          const data = JSON.parse(/^data: (.*)$/m.exec(block)?.[1] ?? "null");
          if (event === "sources") patchLast((m) => ({ ...m, sources: data }));
          else if (event === "products") patchLast((m) => ({ ...m, products: data }));
          else if (event === "token") patchLast((m) => ({ ...m, content: m.content + data.t }));
          else if (event === "error") throw new Error(data.message);
        }
      }
      patchLast((m) => ({ ...m, pending: false }));
    } catch (e) {
      if ((e as Error).name === "AbortError") patchLast((m) => ({ ...m, pending: false, content: m.content || "(réponse interrompue)" }));
      else patchLast((m) => ({ ...m, pending: false, error: true, content: m.content ? `${m.content}\n\n${(e as Error).message}` : (e as Error).message }));
    } finally {
      setBusy(false);
      ctrl = undefined;
    }
  }

  return {
    messages, busy, status, open, setOpen, ask, poll,
    stop: () => ctrl?.abort(),
    clear: () => { ctrl?.abort(); save([]); },
  };
});
