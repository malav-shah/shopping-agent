import { useEffect, useRef } from "react";
import type { ChatEntry } from "../types";
import { ProductCards } from "./ProductCards";
import { PaymentPicker } from "./PaymentPicker";
import { CardForm } from "./CardForm";
import { UpiPay } from "./UpiPay";
import { OrderStatusChip } from "./OrderStatusChip";

interface Props { entries: ChatEntry[]; sessionId: string;
                  send: (t: string, showAsUser?: boolean) => void; }

export function MessageList({ entries, sessionId, send }: Props) {
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), [entries]);

  return (
    <div className="messages">
      {entries.map((entry, i) => {
        if (entry.kind !== "event")
          return <div key={i} className={`bubble ${entry.kind}`}>{entry.text}</div>;
        const e = entry.event;
        switch (e.type) {
          case "products": return <ProductCards key={i} products={e.products} send={send} />;
          case "checkout": return (
            <div key={i} className="card-panel">
              🧾 Order <code>{e.order_id}</code> — total <strong>₹{e.total_inr.toLocaleString("en-IN")}</strong>
            </div>);
          case "payment_methods": return <PaymentPicker key={i} totalInr={e.total_inr} send={send} />;
          case "card_form": return (
            <CardForm key={i} sessionId={sessionId} orderId={e.order_id}
                      mode={e.mode} cardToken={e.card_token} send={send} />);
          case "upi": return <UpiPay key={i} intentUrl={e.intent_url} variant={e.variant} />;
          case "order_status": return <OrderStatusChip key={i} orderId={e.order_id} status={e.status} />;
          case "error": return <div key={i} className="bubble agent">⚠️ {e.text}</div>;
          default: return null;
        }
      })}
      <div ref={endRef} />
    </div>
  );
}
