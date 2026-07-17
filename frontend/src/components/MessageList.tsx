import { useEffect, useRef } from "react";
import Markdown from "react-markdown";
import type { ChatEntry } from "../types";
import { ProductCards } from "./ProductCards";
import { PaymentPicker } from "./PaymentPicker";
import { CardForm } from "./CardForm";
import { UpiPay } from "./UpiPay";
import { OrderStatusChip } from "./OrderStatusChip";

interface Props { entries: ChatEntry[]; sessionId: string; busy: boolean;
                  send: (t: string, showAsUser?: boolean) => void; }

export function MessageList({ entries, sessionId, busy, send }: Props) {
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), [entries, busy]);

  return (
    <div className="messages">
      {entries.length === 0 && !busy && (
        <div className="welcome">
          <span className="welcome-mark">❋</span>
          <h2>What can I find for you?</h2>
          <p>Browse the shelves, fill your basket, and pay right here in chat — cards or UPI, all on the Juspay sandbox.</p>
          <div className="suggestions">
            {["Wireless headphones under ₹10,000", "Something for my home office", "Books under ₹1,000"].map((s) => (
              <button key={s} className="suggestion" onClick={() => send(s)}>{s}</button>
            ))}
          </div>
        </div>
      )}
      {entries.map((entry, i) => {
        if (entry.kind === "user")
          return <div key={i} className="bubble user">{entry.text}</div>;
        if (entry.kind === "agent")
          return <div key={i} className="bubble agent"><Markdown>{entry.text}</Markdown></div>;
        const e = entry.event;
        switch (e.type) {
          case "products": return <ProductCards key={i} products={e.products} send={send} />;
          case "checkout": return (
            <div key={i} className="card-panel checkout-note">
              <span className="checkout-label">Order</span>
              <code>{e.order_id}</code>
              <span className="checkout-total">₹{e.total_inr.toLocaleString("en-IN")}</span>
            </div>);
          case "payment_methods": return <PaymentPicker key={i} totalInr={e.total_inr} send={send} />;
          case "card_form": return (
            <CardForm key={i} sessionId={sessionId} orderId={e.order_id}
                      mode={e.mode} cardToken={e.card_token} send={send} />);
          case "upi": return <UpiPay key={i} intentUrl={e.intent_url} variant={e.variant} />;
          case "order_status": return <OrderStatusChip key={i} orderId={e.order_id} status={e.status} />;
          case "error": return <div key={i} className="bubble agent error-bubble"><Markdown>{e.text}</Markdown></div>;
          default: return null;
        }
      })}
      {busy && (
        <div className="bubble agent typing" aria-label="Agent is thinking">
          <span /><span /><span />
        </div>
      )}
      <div ref={endRef} />
    </div>
  );
}
