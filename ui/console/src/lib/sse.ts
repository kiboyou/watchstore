/*
 * Alertes en direct par Server-Sent Events. EventSource ne permet pas d'en-tête Authorization :
 * on utilise fetch en flux, ce qui garde le même jeton que le reste de l'application.
 * Entrée : GET /v1/dashboard/alerts/stream (service Dashboard, text/event-stream) avec `Authorization: Bearer`.
 * Lecture : découpage sur les lignes vides, seule la ligne « data: » (JSON d'une alerte) est gardée ;
 * les commentaires « : keep-alive » envoyés chaque seconde par le serveur sont ignorés.
 * Sortie : onAlert(LiveAlert) pour chaque alerte ; renvoie une fonction d'arrêt (AbortController).
 * Reconnexion : après une coupure ou une erreur, nouvelle tentative au bout de 2 s, avec un jeton renouvelé si besoin.
 * Utilisé uniquement par lib/alerts.ts (une seule connexion pour toute la console).
 */
import { accessToken } from "./auth";

export type LiveAlert = { alert_id: string; alert_type: string; severity: string; subject_id: string; message: string; detected_at: string };

export function subscribeAlerts(onAlert: (a: LiveAlert) => void): () => void {
  const ctrl = new AbortController();
  (async () => {
    while (!ctrl.signal.aborted) {
      try {
        const t = await accessToken();
        const r = await fetch("/v1/dashboard/alerts/stream", { headers: t ? { Authorization: `Bearer ${t}` } : {}, signal: ctrl.signal });
        const reader = r.body!.pipeThrough(new TextDecoderStream()).getReader();
        let buf = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += value;
          let i;
          while ((i = buf.indexOf("\n\n")) >= 0) {
            const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
            const data = chunk.split("\n").find((l) => l.startsWith("data: "));
            if (data) onAlert(JSON.parse(data.slice(6)));
          }
        }
      } catch { /* reconnexion ci-dessous */ }
      await new Promise((res) => setTimeout(res, 2000));
    }
  })();
  return () => ctrl.abort();
}
