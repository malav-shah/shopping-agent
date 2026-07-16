import type { UiEvent } from "./types";

const BASE = "http://localhost:8000";

/** POST /chat and invoke onEvent for each SSE data frame until "done". */
export async function streamChat(
  sessionId: string, message: string, onEvent: (e: UiEvent) => void,
): Promise<void> {
  const res = await fetch(`${BASE}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  if (!res.ok || !res.body) throw new Error(`chat failed: ${res.status}`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const frame = buf.slice(0, idx); buf = buf.slice(idx + 2);
      if (frame.startsWith("data: ")) onEvent(JSON.parse(frame.slice(6)) as UiEvent);
    }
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
  if (!res.ok) throw new Error(`payment failed: ${res.status}`);
}
