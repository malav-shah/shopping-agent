"""Cart operations and idempotent checkout summaries.

checkout_summary mints the local order ID, which is also used as the Juspay
order_id. Re-calling it with an unchanged cart returns the same 'created'
order (idempotency guardrail from the spec).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid

from app.catalog import get_product


def add_to_cart(conn: sqlite3.Connection, session_id: str, product_id: str, qty: int = 1) -> None:
    if qty < 1:
        raise ValueError(f"qty must be >= 1, got {qty}")
    if get_product(conn, product_id) is None:
        raise ValueError(f"Unknown product: {product_id}")
    conn.execute(
        "INSERT INTO cart_items (session_id, product_id, qty) VALUES (?, ?, ?) "
        "ON CONFLICT(session_id, product_id) DO UPDATE SET qty = qty + excluded.qty",
        (session_id, product_id, qty),
    )
    conn.commit()


def remove_from_cart(conn: sqlite3.Connection, session_id: str, product_id: str) -> None:
    conn.execute(
        "DELETE FROM cart_items WHERE session_id = ? AND product_id = ?",
        (session_id, product_id),
    )
    conn.commit()


def view_cart(conn: sqlite3.Connection, session_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT c.product_id, p.name, c.qty, p.price_inr AS unit_price_inr, "
        "c.qty * p.price_inr AS line_total_inr "
        "FROM cart_items c JOIN products p ON p.id = c.product_id "
        "WHERE c.session_id = ? ORDER BY p.name",
        (session_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def clear_cart(conn: sqlite3.Connection, session_id: str) -> None:
    conn.execute("DELETE FROM cart_items WHERE session_id = ?", (session_id,))
    conn.commit()


def _cart_hash(items: list[dict]) -> str:
    canonical = sorted((i["product_id"], i["qty"]) for i in items)
    return hashlib.sha256(json.dumps(canonical).encode()).hexdigest()[:16]


def checkout_summary(conn: sqlite3.Connection, session_id: str) -> dict:
    items = view_cart(conn, session_id)
    if not items:
        raise ValueError("Cart is empty")
    total = sum(i["line_total_inr"] for i in items)
    chash = _cart_hash(items)

    existing = conn.execute(
        "SELECT order_id FROM orders WHERE session_id = ? AND cart_hash = ? AND status = 'created'",
        (session_id, chash),
    ).fetchone()
    if existing:
        order_id = existing["order_id"]
    else:
        order_id = "ord_" + uuid.uuid4().hex[:12]
        conn.execute(
            "INSERT INTO orders (order_id, session_id, items_json, amount_inr, cart_hash) "
            "VALUES (?, ?, ?, ?, ?)",
            (order_id, session_id, json.dumps(items), total, chash),
        )
        conn.commit()
    return {"order_id": order_id, "items": items, "total_inr": total}
