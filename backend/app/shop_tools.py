"""In-process tools for the agent, created per chat session so handlers
close over (session_id, conn, juspay) — no contextvars, no globals.

make_shop_tools returns {tool_name: ShopTool}; app.agent declares them to
Gemini as function declarations and dispatches calls to the handlers.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Awaitable, Callable

from app import cart, catalog, orders
from app.events import push
from app.juspay_client import TERMINAL_STATUSES


@dataclass
class ShopTool:
    name: str
    description: str
    input_schema: dict  # JSON schema ({"type": "object", "properties": ..., "required": ...})
    handler: Callable[[dict], Awaitable[dict]]


_PY_TYPES = {str: "string", int: "integer", bool: "boolean", float: "number"}


def _normalize_schema(schema: dict) -> dict:
    """Accept either a full JSON schema or a {param: python-type} shorthand
    (shorthand marks every param required, like the original SDK did)."""
    if "type" in schema or "properties" in schema:
        return schema
    props = {k: {"type": _PY_TYPES[v]} for k, v in schema.items()}
    out: dict = {"type": "object", "properties": props}
    if props:
        out["required"] = list(props)
    return out


def tool(name: str, description: str, schema: dict):
    def deco(fn: Callable[[dict], Awaitable[dict]]) -> ShopTool:
        return ShopTool(name, description, _normalize_schema(schema), fn)
    return deco


def _text(payload) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload)}]}


def make_shop_tools(session_id: str, conn: sqlite3.Connection, juspay) -> dict:
    @tool("search_products", "Search the product catalog by keyword, optional category and max price (INR).",
          {"type": "object",
           "properties": {"query": {"type": "string"}, "category": {"type": "string"},
                          "max_price": {"type": "integer"}},
           "required": ["query"]})
    async def search_products(args):
        results = catalog.search_products(
            conn, args.get("query", ""), args.get("category") or None, args.get("max_price"))
        push(session_id, {"type": "products", "products": results})
        return _text(results)

    @tool("get_product", "Get full details for one product.", {"product_id": str})
    async def get_product(args):
        p = catalog.get_product(conn, args["product_id"])
        return _text(p or {"error": "not found"})

    @tool("add_to_cart", "Add a product to the cart.",
          {"type": "object",
           "properties": {"product_id": {"type": "string"}, "qty": {"type": "integer"}},
           "required": ["product_id"]})
    async def add_to_cart(args):
        try:
            cart.add_to_cart(conn, session_id, args["product_id"], args.get("qty", 1))
        except ValueError as e:
            return _text({"error": str(e)})
        items = cart.view_cart(conn, session_id)
        push(session_id, {"type": "cart", "items": items})
        return _text(items)

    @tool("remove_from_cart", "Remove a product from the cart.", {"product_id": str})
    async def remove_from_cart(args):
        cart.remove_from_cart(conn, session_id, args["product_id"])
        items = cart.view_cart(conn, session_id)
        push(session_id, {"type": "cart", "items": items})
        return _text(items)

    @tool("view_cart", "View the current cart.", {})
    async def view_cart(args):
        return _text(cart.view_cart(conn, session_id))

    @tool("checkout_summary",
          "Total the cart and mint the local order ID (also used as the Juspay order_id). "
          "Call this before asking the user to confirm payment.", {})
    async def checkout_summary(args):
        try:
            summary = cart.checkout_summary(conn, session_id)
        except ValueError as e:
            return _text({"error": str(e)})
        push(session_id, {"type": "checkout", **summary})
        return _text(summary)

    @tool("offer_payment_methods",
          "Show the payment method picker (new card / saved card / UPI app / UPI QR) for an order. "
          "Only call AFTER the user explicitly confirmed the exact total.", {"order_id": str})
    async def offer_payment_methods(args):
        o = orders.get_order(conn, args["order_id"])
        if not o:
            return _text({"error": "unknown order"})
        push(session_id, {"type": "payment_methods", "order_id": o["order_id"], "total_inr": o["amount_inr"]})
        return _text({"shown": True})

    @tool("request_card_entry",
          "Show the card entry form in the UI. Pass card_token to collect CVV only (saved card). "
          "Card data goes directly to the backend, never through you.",
          {"type": "object",
           "properties": {"order_id": {"type": "string"}, "card_token": {"type": "string"}},
           "required": ["order_id"]})
    async def request_card_entry(args):
        token = args.get("card_token")
        push(session_id, {"type": "card_form", "order_id": args["order_id"],
                          "mode": "cvv" if token else "full", "card_token": token})
        return _text({"shown": True, "note": "User is entering card details; you'll get a "
                                             "'Payment submitted' message when done."})

    @tool("show_upi",
          "Render a UPI intent URL in the UI as a deep-link button (variant='intent') or QR code (variant='qr').",
          {"type": "object",
           "properties": {"order_id": {"type": "string"}, "intent_url": {"type": "string"},
                          "variant": {"type": "string"}},
           "required": ["order_id", "intent_url"]})
    async def show_upi(args):
        push(session_id, {"type": "upi", "order_id": args["order_id"],
                          "intent_url": args["intent_url"], "variant": args.get("variant", "qr")})
        return _text({"shown": True})

    @tool("wait_for_payment",
          "Poll Juspay order status until terminal (CHARGED/failed) or timeout; updates the local order. "
          "Call after a payment was submitted. Re-call if it returns PENDING.",
          {"type": "object",
           "properties": {"order_id": {"type": "string"}, "timeout_s": {"type": "integer"}},
           "required": ["order_id"]})
    async def wait_for_payment(args):
        oid = args["order_id"]
        if not orders.get_order(conn, oid):
            return _text({"error": "unknown order"})
        status = await juspay.poll_until_terminal(oid, timeout_s=min(args.get("timeout_s", 120), 240))
        s = str(status.get("status", "PENDING")).upper()
        if s in TERMINAL_STATUSES:
            orders.set_status(conn, oid, s)
        if s == "CHARGED":
            cart.clear_cart(conn, session_id)
        push(session_id, {"type": "order_status", "order_id": oid, "status": s})
        return _text({"order_id": oid, "status": s, "detail": status})

    @tool("get_payment_result", "Get the recorded result of a direct-path card payment.", {"order_id": str})
    async def get_payment_result(args):
        return _text(orders.get_payment_result(conn, args["order_id"]) or {"error": "no payment recorded"})

    @tool("list_orders", "List this session's orders with statuses.", {})
    async def list_orders(args):
        return _text(orders.list_orders(conn, session_id))

    @tool("check_refundable", "Check whether an order can be refunded (must be CHARGED).", {"order_id": str})
    async def check_refundable(args):
        return _text({"order_id": args["order_id"],
                      "refundable": orders.is_refundable(conn, args["order_id"])})

    tools = {t.name: t for t in [
        search_products, get_product, add_to_cart, remove_from_cart, view_cart,
        checkout_summary, offer_payment_methods, request_card_entry, show_upi,
        wait_for_payment, get_payment_result, list_orders, check_refundable,
    ]}
    tools["_juspay"] = juspay  # test hook
    return tools
