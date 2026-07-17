import type { UiEvent } from "./types";

// Same-origin via the Vite dev proxy (see vite.config.ts) — works from
// localhost and from phones on the LAN without CORS or extra firewall rules.
const BASE = "/api";

export class HttpError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** POST /chat and invoke onEvent for each SSE data frame until "done". */
export async function streamChat(
  sessionId: string, message: string, onEvent: (e: UiEvent) => void,
): Promise<void> {
  const res = await fetch(`${BASE}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  if (!res.ok || !res.body) throw new HttpError(res.status, `chat failed: ${res.status}`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const frame = buf.slice(0, idx); buf = buf.slice(idx + 2);
        if (!frame.startsWith("data: ")) continue;
        try {
          onEvent(JSON.parse(frame.slice(6)) as UiEvent);
        } catch (err) {
          console.warn("skipping malformed SSE frame", frame, err);
        }
      }
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}

export async function payCard(body: {
  session_id: string; order_id: string;
  card: Record<string, string | boolean>;
}): Promise<void> {
  const res = await fetch(`${BASE}/pay/card`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.json().then((b) => b?.detail).catch(() => null);
    throw new HttpError(res.status, detail || `payment failed: ${res.status}`);
  }
}
