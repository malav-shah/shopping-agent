export interface Product {
  id: string; name: string; description: string;
  category: string; price_inr: number; emoji: string;
}
export interface CartItem {
  product_id: string; name: string; qty: number;
  unit_price_inr: number; line_total_inr: number;
}

export type UiEvent =
  | { type: "text"; text: string }
  | { type: "products"; products: Product[] }
  | { type: "cart"; items: CartItem[] }
  | { type: "checkout"; order_id: string; items: CartItem[]; total_inr: number }
  | { type: "payment_methods"; order_id: string; total_inr: number }
  | { type: "card_form"; order_id: string; mode: "full" | "cvv"; card_token?: string | null }
  | { type: "upi"; order_id: string; intent_url: string; variant: "intent" | "qr" }
  | { type: "order_status"; order_id: string; status: string }
  | { type: "error"; text: string }
  | { type: "done" };

/** One rendered chat entry. Structured events become dedicated bubbles. */
export type ChatEntry =
  | { kind: "user"; text: string }
  | { kind: "agent"; text: string }
  | { kind: "event"; event: Exclude<UiEvent, { type: "text" } | { type: "done" }> };
