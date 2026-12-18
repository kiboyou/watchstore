/*
 * Flux d'alertes partagé par toute la console : une seule connexion SSE, l'historique récent, un son et une notification.
 * Son : critique = double bip aigu, attention = un bip, info = silencieux (les paniers abandonnés sont trop fréquents) ;
 * au plus un son toutes les 3 s, sauf playAlert(..., true) (bouton « Tester le son »).
 * Entrées : historique GET /v1/dashboard/alerts (sans son) puis le direct de subscribeAlerts() (lib/sse.ts) ; les alertes
 * sont produites par les jobs Spark et lues par le service Dashboard dans la table alerts du schéma analytics.
 * Sortie : liveAlerts() = { alerts (50 max, dédoublonnées sur alert_id), latest (toast 8 s), dismiss, muted, toggleMute, stop }.
 * Réglage du son gardé dans localStorage (clé watchstore.sound). Singleton créé par createRoot ; resetAlerts() à la déconnexion.
 */
import { courierOnly } from "./auth";
import { createRoot, createSignal } from "solid-js";
import { dashboardApi } from "../api/client";
import { subscribeAlerts, type LiveAlert } from "./sse";

const KEY = "watchstore.sound";
const readMuted = () => { try { return localStorage.getItem(KEY) === "off"; } catch { return false; } };

let ctx: AudioContext | null = null;
let lastSound = 0;

function beep(freq: number, start: number, length = 0.16) {
  const osc = ctx!.createOscillator(), gain = ctx!.createGain();
  osc.type = "sine"; osc.frequency.value = freq;
  gain.gain.setValueAtTime(0.0001, ctx!.currentTime + start);
  gain.gain.exponentialRampToValueAtTime(0.25, ctx!.currentTime + start + 0.02);
  gain.gain.exponentialRampToValueAtTime(0.0001, ctx!.currentTime + start + length);
  osc.connect(gain).connect(ctx!.destination);
  osc.start(ctx!.currentTime + start); osc.stop(ctx!.currentTime + start + length + 0.02);
}

/** Joue le son d'un niveau ; « force » ignore la limite d'un son toutes les 3 s (bouton Tester). */
export function playAlert(severity: string, force = false) {
  if (severity === "info" || (!force && Date.now() - lastSound < 3000)) return;
  try {
    ctx ??= new AudioContext();
    if (ctx.state === "suspended") void ctx.resume();
    lastSound = Date.now();
    if (severity === "critical") { beep(988, 0); beep(988, 0.22); beep(1319, 0.44, 0.3); } else beep(660, 0, 0.25);
  } catch { /* navigateur sans Web Audio : pas de son */ }
}

function create() {
  const [alerts, setAlerts] = createSignal<LiveAlert[]>([]);
  const [latest, setLatest] = createSignal<LiveAlert | null>(null);
  const [muted, setMuted] = createSignal(readMuted());
  let timer: ReturnType<typeof setTimeout> | undefined;

  // Un livreur n'a pas accès aux alertes : ni historique ni flux en direct (sinon 403 à répétition)
  if (courierOnly()) return { alerts, latest, dismiss: () => setLatest(null), muted, toggleMute: () => {}, stop: () => {} };
  // Historique : les 50 dernières (sans son), puis le direct par-dessus
  void dashboardApi.GET("/dashboard/alerts").then((r) => {
    const recent = (r.data ?? []) as unknown as LiveAlert[];
    setAlerts((live) => [...live, ...recent.filter((x) => !live.some((l) => l.alert_id === x.alert_id))].slice(0, 50));
  });
  const stop = subscribeAlerts((a) => {
    setAlerts((l) => [a, ...l.filter((x) => x.alert_id !== a.alert_id)].slice(0, 50));
    if (a.severity === "info") return;
    if (!muted()) playAlert(a.severity);
    setLatest(a);
    clearTimeout(timer);
    timer = setTimeout(() => setLatest(null), 8000);
  });
  const toggleMute = () => {
    const m = !muted(); setMuted(m);
    try { localStorage.setItem(KEY, m ? "off" : "on"); } catch { /* stockage indisponible : réglage pour la session */ }
    if (!m) playAlert("warning", true);   // confirme que le son marche (et débloque l'audio par ce clic)
  };
  return { alerts, latest, dismiss: () => setLatest(null), muted, toggleMute, stop };
}

let shared: ReturnType<typeof create> | null = null;
let dispose: (() => void) | null = null;

export function liveAlerts() {
  if (!shared) shared = createRoot((d) => { dispose = d; return create(); });
  return shared;
}
export function resetAlerts() { shared?.stop(); dispose?.(); shared = null; dispose = null; }
