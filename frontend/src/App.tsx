import { useCallback, useRef, useState } from "react";
import { streamChat, HttpError } from "./api";
import type { CartItem, ChatEntry, UiEvent } from "./types";
import { MessageList } from "./components/MessageList";
import { CartView } from "./components/CartView";

const SESSION_ID = `web_${Math.random().toString(36).slice(2, 10)}`;

export default function App() {
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [cart, setCart] = useState<CartItem[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);

  const handleEvent = useCallback((e: UiEvent) => {
    if (e.type === "done") return;
    if (e.type === "cart") { setCart(e.items); return; }
    if (e.type === "text" || e.type === "error") {
      setEntries((prev) => [...prev, { kind: "agent", text: e.text }]);
    } else {
      setEntries((prev) => [...prev, { kind: "event", event: e }]);
    }
  }, []);

  const pendingRef = useRef<{ text: string; showAsUser: boolean } | null>(null);

  const send = useCallback(async (text: string, showAsUser = true) => {
    if (!text.trim()) return;
    if (busyRef.current) { pendingRef.current = { text, showAsUser }; return; }
    busyRef.current = true; setBusy(true);
    if (showAsUser) setEntries((prev) => [...prev, { kind: "user", text }]);
    try {
      await streamChat(SESSION_ID, text, handleEvent);
    } catch (err) {
      const msg = err instanceof HttpError && err.status === 409
        ? "⏳ The agent is still responding — try again in a moment."
        : "⚠️ Connection error — is the backend running?";
      setEntries((prev) => [...prev, { kind: "agent", text: msg }]);
    } finally {
      busyRef.current = false; setBusy(false);
      const next = pendingRef.current;
      if (next) { pendingRef.current = null; send(next.text, next.showAsUser); }
    }
  }, [handleEvent]);

  return (
    <div className="app">
      <main className="chat">
        <header>
          <h1><span className="brand-mark">❋</span> Shop Agent</h1>
          <span className="badge">Juspay sandbox</span>
        </header>
        <MessageList entries={entries} sessionId={SESSION_ID} busy={busy} send={send} />
        <form className="composer" onSubmit={(e) => { e.preventDefault(); send(input); setInput(""); }}>
          <input value={input} onChange={(e) => setInput(e.target.value)}
                 placeholder="Ask for anything — headphones, yoga mats, books…" disabled={busy} />
          <button disabled={busy || !input.trim()}>{busy ? "Thinking…" : "Send"}</button>
        </form>
      </main>
      <aside className="sidebar"><CartView items={cart} /></aside>
    </div>
  );
}
