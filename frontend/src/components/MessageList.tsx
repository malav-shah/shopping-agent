// Replaced in Task 11 with structured event rendering.
import type { ChatEntry } from "../types";
export function MessageList({ entries }: { entries: ChatEntry[]; sessionId: string;
    send: (t: string, s?: boolean) => void }) {
  return <div className="messages">{entries.map((e, i) =>
    <div key={i} className={`bubble ${e.kind === "user" ? "user" : "agent"}`}>
      {e.kind === "event" ? JSON.stringify(e.event) : e.text}</div>)}</div>;
}
