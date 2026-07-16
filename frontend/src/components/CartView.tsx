// Replaced in Task 11.
import type { CartItem } from "../types";
export function CartView({ items }: { items: CartItem[] }) {
  return <div><h3>Cart</h3>{items.map((i) => <div key={i.product_id}>{i.name} ×{i.qty}</div>)}</div>;
}
