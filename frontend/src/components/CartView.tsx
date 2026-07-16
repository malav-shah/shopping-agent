import type { CartItem } from "../types";

export function CartView({ items }: { items: CartItem[] }) {
  const total = items.reduce((s, i) => s + i.line_total_inr, 0);
  return (
    <div>
      <h3>🛒 Cart</h3>
      {items.length === 0 && <p style={{ color: "#888" }}>Empty</p>}
      {items.map((i) => (
        <div key={i.product_id} style={{ display: "flex", justifyContent: "space-between", padding: "6px 0" }}>
          <span>{i.name} ×{i.qty}</span><span>₹{i.line_total_inr.toLocaleString("en-IN")}</span>
        </div>
      ))}
      {items.length > 0 && (
        <div style={{ borderTop: "1px solid #eee", marginTop: 8, paddingTop: 8, fontWeight: 700,
                      display: "flex", justifyContent: "space-between" }}>
          <span>Total</span><span>₹{total.toLocaleString("en-IN")}</span>
        </div>
      )}
    </div>
  );
}
