import { useCallback, useRef, useState } from "react";
import { streamChat } from "./api";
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

  const send = useCallback(async (text: string, showAsUser = true) => {
    if (busyRef.current || !text.trim()) return;
    busyRef.current = true; setBusy(true);
    if (showAsUser) setEntries((prev) => [...prev, { kind: "user", text }]);
    try {
      await streamChat(SESSION_ID, text, handleEvent);
    } catch {
      setEntries((prev) => [...prev, { kind: "agent", text: "⚠️ Connection error — is the backend running?" }]);
    } finally {
      busyRef.current = false; setBusy(false);
    }
  }, [handleEvent]);

  return (
    <div className="app">
      <main className="chat">
        <header><h1>🛍️ Shop Agent</h1><span className="badge">Juspay sandbox</span></header>
        <MessageList entries={entries} sessionId={SESSION_ID} send={send} />
        <form className="composer" onSubmit={(e) => { e.preventDefault(); send(input); setInput(""); }}>
          <input value={input} onChange={(e) => setInput(e.target.value)}
                 placeholder="Try: find me wireless headphones under ₹10,000" disabled={busy} />
          <button disabled={busy || !input.trim()}>{busy ? "…" : "Send"}</button>
        </form>
      </main>
      <aside className="sidebar"><CartView items={cart} /></aside>
    </div>
  );
}
