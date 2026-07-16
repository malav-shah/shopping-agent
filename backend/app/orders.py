"""Local order records: status transitions, payment results, refundability."""
from __future__ import annotations

import json
import sqlite3

from app.cart import _cart_hash, view_cart

STATUS_CREATED = "created"
STATUS_CHARGED = "CHARGED"


def get_order(conn: sqlite3.Connection, order_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if not row:
        return None
    o = dict(row)
    o["items"] = json.loads(o.pop("items_json"))
    return o


def list_orders(conn: sqlite3.Connection, session_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT order_id FROM orders WHERE session_id = ? ORDER BY created_at DESC",
        (session_id,),
    ).fetchall()
    return [get_order(conn, r["order_id"]) for r in rows]


def set_status(conn: sqlite3.Connection, order_id: str, status: str) -> None:
    cur = conn.execute("UPDATE orders SET status = ? WHERE order_id = ?", (status, order_id))
    if cur.rowcount == 0:
        raise ValueError(f"Unknown order: {order_id}")
    conn.commit()


def record_payment_result(
    conn: sqlite3.Connection, order_id: str, method: str, txn_id: str | None, result: dict
) -> None:
    cur = conn.execute(
        "UPDATE orders SET payment_method = ?, txn_id = ?, txn_result_json = ? WHERE order_id = ?",
        (method, txn_id, json.dumps(result), order_id),
    )
    if cur.rowcount == 0:
        raise ValueError(f"Unknown order: {order_id}")
    conn.commit()


def get_payment_result(conn: sqlite3.Connection, order_id: str) -> dict | None:
    o = get_order(conn, order_id)
    if not o or not o.get("txn_result_json"):
        return None
    return {
        "order_id": order_id,
        "method": o["payment_method"],
        "txn_id": o["txn_id"],
        "order_status": o["status"],
        "result": json.loads(o["txn_result_json"]),
    }


def is_refundable(conn: sqlite3.Connection, order_id: str) -> bool:
    o = get_order(conn, order_id)
    return bool(o and o["status"] == STATUS_CHARGED)


PAYABLE_STATUSES = {STATUS_CREATED, "AUTHORIZATION_FAILED", "AUTHENTICATION_FAILED", "JUSPAY_DECLINED"}


def is_payable(conn: sqlite3.Connection, order_id: str, session_id: str) -> bool:
    """Payable = belongs to the session, not already charged/refunded/pending,
    and matches the session's CURRENT cart (same rule checkout_summary uses to
    reuse an order). Failed payments stay payable so the agent can retry the
    same order_id per the spec."""
    o = get_order(conn, order_id)
    if not o or o["session_id"] != session_id or o["status"] not in PAYABLE_STATUSES:
        return False
    return _cart_hash(view_cart(conn, session_id)) == o["cart_hash"]


def get_default_customer_id(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT value FROM kv WHERE key = 'default_customer_id'").fetchone()
    return row["value"] if row else None


def set_default_customer_id(conn: sqlite3.Connection, customer_id: str) -> None:
    conn.execute(
        "INSERT INTO kv (key, value) VALUES ('default_customer_id', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (customer_id,),
    )
    conn.commit()
