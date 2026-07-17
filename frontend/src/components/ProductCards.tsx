import type { Product } from "../types";

export function ProductCards({ products, send }: { products: Product[]; send: (t: string) => void }) {
  if (!products.length) return <div className="card-panel">No products found.</div>;
  return (
    <div className="card-panel">
      <div className="product-grid">
        {products.map((p) => (
          <div className="product" key={p.id}>
            <div className="emoji">{p.emoji}</div>
            <div className="name">{p.name}</div>
            <div className="price">₹{p.price_inr.toLocaleString("en-IN")}</div>
            <button className="btn" onClick={() => send(`Add ${p.name} (${p.id}) to my cart`)}>Add</button>
          </div>
        ))}
      </div>
    </div>
  );
}
