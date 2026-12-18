/*
 * Interface de l'assistant (chatbot RAG) : ChatPanel (conversation), AssistantBubble (bulle flottante, toutes les pages
 *   sauf /assistant) ; la page plein écran est pages/AssistantPage.tsx. État et appels réseau : chat.ts.
 * Texte des réponses rendu SANS innerHTML (aucune injection possible) : paragraphes, listes « - » ou « 1. », **gras**,
 *   et renvois [n] transformés en pastilles cliquables vers la source n (fiche produit ou page de la boutique).
 * ProductCards : fiches des montres renvoyées par l'assistant (photo ou illustration WatchVisual, prix, promotion,
 *   stock en direct, lien vers la fiche, ajout au panier) ; ces chiffres viennent du code, pas du modèle.
 * Accessibilité : journal aria-live, Entrée pour envoyer (Maj+Entrée : nouvelle ligne), Échap ferme la bulle,
 *   bouton Arrêter pendant la génération ; prefers-reduced-motion respecté (styles.css, bloc Assistant).
 */
import { A, useLocation } from "@solidjs/router";
import { createEffect, createSignal, For, type JSX, on, onMount, Show } from "solid-js";
import { assistant, type Card, type Msg, type Source, SUGGESTIONS } from "./chat";
import { euros } from "./format";
import { I, Icon } from "./icons";
import { store } from "./store";
import { WatchVisual } from "./WatchArt";

function inline(text: string, sources: Source[] = []): JSX.Element[] {
  const out: JSX.Element[] = [];
  const re = /\*\*(.+?)\*\*|\[(\d+)\]/g;
  let last = 0, m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1] !== undefined) out.push(<strong>{m[1]}</strong>);
    else {
      const s = sources.find((x) => x.n === Number(m![2]));
      out.push(!s ? <></> : s.url ? <A href={s.url} class="cite" title={s.title}>{m[2]}</A>
        : <span class="cite" title={s.title}>{m[2]}</span>);
    }
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function RichText(props: { text: string; sources?: Source[] }) {
  const blocks = () => {
    const res: { list?: "ul" | "ol"; lines: string[] }[] = [];
    for (const raw of props.text.split("\n")) {
      const line = raw.trim();
      if (!line) { res.push({ lines: [] }); continue; }
      const li = /^(?:[-*•]|(\d+)[.)])\s+(.*)$/.exec(line);
      const kind = li ? (li[1] ? "ol" : "ul") : undefined;
      const prev = res[res.length - 1];
      if (prev && prev.list === kind && (kind || prev.lines.length)) prev.lines.push(li ? li[2]! : line);
      else res.push({ list: kind, lines: [li ? li[2]! : line] });
    }
    return res.filter((b) => b.lines.length);
  };
  return (
    <For each={blocks()}>{(b) =>
      b.list === "ul" ? <ul><For each={b.lines}>{(l) => <li>{inline(l, props.sources)}</li>}</For></ul>
      : b.list === "ol" ? <ol><For each={b.lines}>{(l) => <li>{inline(l, props.sources)}</li>}</For></ol>
      : <p><For each={b.lines}>{(l, i) => <>{i() > 0 && <br />}{inline(l, props.sources)}</>}</For></p>
    }</For>
  );
}

function ProductCards(props: { items: Card[]; onNavigate?: () => void }) {
  const stock = (n?: number) => n === undefined ? "" : n <= 0 ? "Rupture de stock" : n <= 3 ? `Plus que ${n} en stock` : "En stock";
  return (
    <div class="msg-cards">
      <For each={props.items}>{(p) =>
        <div class="mcard">
          <A href={p.url} class="mcard-visual" onClick={props.onNavigate} title={`Voir ${p.name}`}><WatchVisual p={p} /></A>
          <div class="mcard-info">
            <span class="eyebrow">{p.brand}</span>
            <A href={p.url} onClick={props.onNavigate} class="mcard-name">{p.name}</A>
            <div class="mcard-price"><b>{euros(p.currentPrice.cents)}</b>
              <Show when={p.currentPrice.cents < p.price.cents}><s>{euros(p.price.cents)}</s></Show></div>
            <span class={`mcard-stock ${(p.available ?? 1) <= 0 ? "out" : (p.available ?? 9) <= 3 ? "low" : ""}`}>{stock(p.available)}</span>
          </div>
          <button class="iconbtn mcard-add" disabled={(p.available ?? 0) <= 0} onClick={() => store.add(p)}
            aria-label={`Ajouter ${p.name} au panier`} title={(p.available ?? 0) <= 0 ? "En rupture de stock" : "Ajouter au panier"}><Icon d={I.bag} size={18} /></button>
        </div>}</For>
    </div>
  );
}

function Bubble(props: { m: Msg; onNavigate?: () => void }) {
  const used = () => {
    const cited = new Set([...props.m.content.matchAll(/\[(\d+)\]/g)].map((x) => Number(x[1])));
    const all = props.m.sources ?? [];
    // Fiches produits déjà affichées en cartes ; le petit modèle oublie parfois de citer : on montre alors les
    // 2 premières sources de FAQ trouvées
    const faq = all.filter((s) => s.kind === "faq");
    return cited.size ? all.filter((s) => cited.has(s.n) && !(s.kind === "product" && props.m.products?.length)) : faq.slice(0, 2);
  };
  return (
    <div class={`msg ${props.m.role} ${props.m.error ? "error" : ""}`}>
      <Show when={props.m.role === "assistant"}><span class="avatar" aria-hidden="true"><Icon d={I.spark} size={16} /></span></Show>
      <div class="msg-body">
        <Show when={props.m.content} fallback={<span class="typing" aria-label="L'assistante écrit"><i /><i /><i /></span>}>
          <RichText text={props.m.content} sources={props.m.sources} />
          <Show when={props.m.pending}><span class="caret" aria-hidden="true" /></Show>
        </Show>
        <Show when={props.m.products?.length}><ProductCards items={props.m.products!} onNavigate={props.onNavigate} /></Show>
        <Show when={!props.m.pending && props.m.role === "assistant" && !props.m.error && used().length}>
          <div class="msg-sources">
            <span>Sources</span>
            <For each={used()}>{(s) => s.url
              ? <A href={s.url} class={`chip ${s.kind}`} onClick={props.onNavigate} title={s.kind === "product" ? "Voir la fiche de la montre" : "Ouvrir la page"}>
                  <b>{s.n}</b>{s.title}</A>
              : <span class={`chip ${s.kind}`} title="Extrait de nos conditions et conseils"><b>{s.n}</b>{s.title}</span>}</For>
          </div>
        </Show>
      </div>
    </div>
  );
}

export function ChatPanel(props: { compact?: boolean; onNavigate?: () => void }) {
  const [text, setText] = createSignal("");
  let log!: HTMLDivElement, input!: HTMLTextAreaElement;
  const send = (q = text()) => { if (!q.trim() || assistant.busy()) return; setText(""); void assistant.ask(q); input?.focus(); };
  createEffect(on(() => assistant.messages(), () => queueMicrotask(() => log && (log.scrollTop = log.scrollHeight))));
  onMount(() => input?.focus());
  const starting = () => assistant.status() === "starting";
  return (
    <div class={`chat ${props.compact ? "compact" : ""}`}>
      <div class="chat-log" ref={log} role="log" aria-live="polite" aria-label="Conversation avec l'assistante">
        <div class="msg assistant intro">
          <span class="avatar" aria-hidden="true"><Icon d={I.spark} size={16} /></span>
          <div class="msg-body"><p>Bonjour, je suis <strong>Léa</strong>, l'assistante WatchStore. Posez-moi vos questions sur nos montres,
            les prix, le stock, la livraison, les retours ou le suivi de votre commande.</p>
            <Show when={starting()}><p class="muted small">Je me prépare (premier démarrage)… je serai prête dans un instant.</p></Show>
          </div>
        </div>
        <For each={assistant.messages()}>{(m) => <Bubble m={m} onNavigate={props.onNavigate} />}</For>
        <Show when={!assistant.messages().length}>
          <div class="suggest" aria-label="Suggestions de questions">
            <For each={props.compact ? SUGGESTIONS.slice(0, 4) : SUGGESTIONS}>{(s) =>
              <button onClick={() => send(s)} disabled={starting()}>{s}</button>}</For>
          </div>
        </Show>
      </div>
      <form class="chat-input" onSubmit={(e) => { e.preventDefault(); send(); }}>
        <textarea ref={input} rows={1} value={text()} maxLength={1000} placeholder={starting() ? "L'assistante se prépare…" : "Écrivez votre question…"}
          aria-label="Votre question" disabled={starting()}
          onInput={(e) => { setText(e.currentTarget.value); e.currentTarget.style.height = "auto"; e.currentTarget.style.height = `${Math.min(e.currentTarget.scrollHeight, 140)}px`; }}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <Show when={assistant.busy()} fallback={
          <button class="send" type="submit" disabled={!text().trim() || starting()} aria-label="Envoyer" title="Envoyer (Entrée)"><Icon d={I.send} size={18} /></button>}>
          <button class="send" type="button" onClick={() => assistant.stop()} aria-label="Arrêter la réponse" title="Arrêter la réponse"><Icon d={I.stop} size={16} /></button>
        </Show>
      </form>
      <p class="chat-note">Assistante automatique : vérifiez les informations importantes. Vos messages ne sont pas conservés.</p>
    </div>
  );
}

export function AssistantBubble() {
  const location = useLocation();
  onMount(() => void assistant.poll());
  const visible = () => ["ready", "starting"].includes(assistant.status()) && location.pathname !== "/assistant";
  const close = () => assistant.setOpen(false);
  return (
    <Show when={visible()}>
      <Show when={assistant.open()}>
        <section class="assistant-pop" role="dialog" aria-label="Assistante WatchStore" onKeyDown={(e) => e.key === "Escape" && close()}>
          <header>
            <span class="avatar" aria-hidden="true"><Icon d={I.spark} size={16} /></span>
            <div><b>Léa · Assistante WatchStore</b><small><i class={`dot ${assistant.status()}`} />{assistant.status() === "ready" ? "En ligne · répond en quelques secondes" : "Se prépare…"}</small></div>
            <Show when={assistant.messages().length}><button class="iconbtn" onClick={() => assistant.clear()} aria-label="Nouvelle conversation" title="Nouvelle conversation"><Icon d={I.trash} size={18} /></button></Show>
            <A href="/assistant" class="iconbtn" onClick={close} aria-label="Ouvrir en plein écran" title="Ouvrir en plein écran"><Icon d={I.expand} size={18} /></A>
            <button class="iconbtn" onClick={close} aria-label="Fermer l'assistante" title="Fermer"><Icon d={I.close} size={18} /></button>
          </header>
          <ChatPanel compact onNavigate={() => { if (window.innerWidth < 640) close(); }} />
        </section>
      </Show>
      <button class={`assistant-fab ${assistant.open() ? "on" : ""}`} onClick={() => assistant.setOpen(!assistant.open())}
        aria-expanded={assistant.open()} aria-label={assistant.open() ? "Fermer l'assistante" : "Une question ? Discuter avec l'assistante"}
        title={assistant.open() ? "Fermer l'assistante" : "Une question ? Discuter avec l'assistante"}>
        <Icon d={assistant.open() ? I.close : I.chat} size={24} />
        <Show when={!assistant.open()}><span class="fab-label">Une question ?</span></Show>
      </button>
    </Show>
  );
}
