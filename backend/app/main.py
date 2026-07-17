"""FastAPI app. create_app takes injected deps so tests run with fakes."""
from __future__ import annotations

import asyncio
import json as _json
import os
import sqlite3
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app import catalog, orders
from app.agent import AgentSession
from app.config import Settings, load_settings
from app.db import init_db
from app.events import queue_for
from app.juspay_client import JuspayClient, server_params

# Demo-user contact details required by Juspay's create_order (single-user prototype).
DEMO_CUSTOMER = {
    "customer_id": "shopping_agent_user",
    "customer_email": "shopper@example.com",
    "customer_phone": "9999999999",
}
RETURN_URL = "http://localhost:5173/payment-return"


class CardPayload(BaseModel):
    card_number: str | None = None
    card_exp_month: str | None = None
    card_exp_year: str | None = None
    name_on_card: str | None = None
    card_token: str | None = None
    card_security_code: str
    save_card: bool = False


class PayCardRequest(BaseModel):
    session_id: str
    order_id: str
    card: CardPayload


class ChatRequest(BaseModel):
    session_id: str
    message: str


def create_app(conn: sqlite3.Connection, juspay, settings: Settings | None) -> FastAPI:
    app = FastAPI(title="shopping-agent")
    # localhost + any LAN origin on the Vite port (phone testing via machine IP).
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"],
                       allow_origin_regex=r"http://[\w.\-]+:5173",
                       allow_methods=["*"], allow_headers=["*"])
    app.state.conn = conn
    app.state.juspay = juspay
    app.state.settings = settings
    app.state.agents = {}

    @app.post("/pay/card")
    async def pay_card(req: PayCardRequest):
        o = orders.get_order(conn, req.order_id)
        if not o:
            raise HTTPException(404, "Unknown order")
        # 404 (not 403) for cross-session access, to avoid an order-id oracle.
        if o["session_id"] != req.session_id:
            raise HTTPException(404, "Unknown order")
        if not orders.is_payable(conn, req.order_id, req.session_id):
            raise HTTPException(409, f"Order is not payable (status: {o['status']})")
        amount = f"{o['amount_inr']}.00"  # Juspay expects a string amount like "100.00"
        customer_id = orders.get_default_customer_id(conn) or DEMO_CUSTOMER["customer_id"]
        # Ensure the Juspay order exists (idempotent on Juspay's side for same order_id).
        await juspay.call("create_order_juspay", {
            "order_id": req.order_id,
            "amount": amount,
            "currency": "INR",
            "customer_id": customer_id,
            "customer_email": DEMO_CUSTOMER["customer_email"],
            "customer_phone": DEMO_CUSTOMER["customer_phone"],
            "return_url": RETURN_URL,
        })
        # create_txn_juspay uses flattened dotted keys per the real juspay-mcp schema.
        txn_args: dict = {
            "order.order_id": req.order_id,
            "order.amount": amount,
            "order.currency": "INR",
            "order.customer_id": customer_id,
            "order.return_url": RETURN_URL,
            "merchant_id": settings.juspay_merchant_id if settings else "test_merchant",
            "payment_method_type": "CARD",
            "card_security_code": req.card.card_security_code,
            "redirect_after_payment": "true",
            "format": "json",
        }
        if req.card.card_token:
            # Not in the MCP schema, but juspay-mcp forwards the payload verbatim to
            # Juspay's /txns, which accepts card_token for saved-card payments.
            txn_args["card_token"] = req.card.card_token
            method = "saved_card"
        else:
            txn_args.update({
                "card_number": req.card.card_number,
                "card_exp_month": req.card.card_exp_month,
                "card_exp_year": req.card.card_exp_year,
                "name_on_card": req.card.name_on_card or "",
                "save_to_locker": req.card.save_card,
            })
            method = "card"
        result = await juspay.call("create_txn_juspay", txn_args)
        # Record first (keep the local trace), then surface transport-level MCP
        # errors as 502 so the agent doesn't long-poll a txn that never started.
        # A gateway decline (valid JSON, e.g. AUTHORIZATION_FAILED) still
        # returns 200/submitted — wait_for_payment resolves that quickly.
        orders.record_payment_result(conn, req.order_id, method=method,
                                     txn_id=result.get("txn_id"), result=result)
        if result.get("is_error"):
            detail = "Payment submission failed at the gateway"
            if "GATEWAY_NOT_FOUND" in str(result.get("raw", "")):
                detail = ("No payment gateway is configured for this sandbox merchant "
                          "(GATEWAY_NOT_FOUND) — enable one on the Juspay sandbox dashboard")
            raise HTTPException(502, detail)
        return {"submitted": True, "order_id": req.order_id}

    @app.get("/orders")
    async def list_orders(session_id: str):
        return orders.list_orders(conn, session_id)

    @app.post("/chat")
    async def chat(req: ChatRequest):
        if req.session_id not in app.state.agents:
            app.state.agents[req.session_id] = AgentSession(
                req.session_id, conn, juspay, settings)
        session: AgentSession = app.state.agents[req.session_id]
        if session.lock.locked():
            raise HTTPException(409, "A turn is already in progress for this session")

        async def stream():
            async with session.lock:
                q = queue_for(req.session_id)
                while not q.empty():  # drain stale events from a disconnected prior stream
                    q.get_nowait()
                turn = asyncio.create_task(session.run_turn(req.message))
                try:
                    while True:
                        event = await q.get()
                        yield f"data: {_json.dumps(event)}\n\n"
                        if event["type"] == "done":
                            break
                finally:
                    await turn
        return StreamingResponse(stream(), media_type="text/event-stream")

    return app


@asynccontextmanager
async def _lifespan(app: FastAPI):
    await app.state.juspay.start()
    yield
    await app.state.juspay.stop()


def build_production_app() -> FastAPI:
    load_dotenv()
    settings = load_settings(os.environ)
    conn = init_db(settings.db_path)
    catalog.seed_products(conn)
    juspay = JuspayClient(server_params(settings))
    app = create_app(conn=conn, juspay=juspay, settings=settings)
    app.router.lifespan_context = _lifespan
    return app
