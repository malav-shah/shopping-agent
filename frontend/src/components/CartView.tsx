import type { CartItem } from "../types";

export function CartView({ items }: { items: CartItem[] }) {
  const total = items.reduce((s, i) => s + i.line_total_inr, 0);
  return (
    <div className="receipt">
      <h3>Basket</h3>
      {items.length === 0 && <p className="receipt-empty">Nothing yet — ask the agent to find you something.</p>}
      {items.map((i) => (
        <div key={i.product_id} className="receipt-line">
          <span className="receipt-name">{i.name} <em>×{i.qty}</em></span>
          <span className="receipt-amount">₹{i.line_total_inr.toLocaleString("en-IN")}</span>
        </div>
      ))}
      {items.length > 0 && (
        <div className="receipt-total">
          <span>Total</span>
          <span className="receipt-amount">₹{total.toLocaleString("en-IN")}</span>
        </div>
      )}
    </div>
  );
}
