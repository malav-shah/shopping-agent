"""End-to-end agent loop (Gemini) against fake Juspay clients.
Needs GEMINI_API_KEY; skipped otherwise. Run:
    uv run pytest tests/integration -m integration -v

The agent dispatches its juspay tools through the injected client, so a single
in-process fake covers both the agent's direct juspay calls (create_order_juspay,
upi_intent, ...) and the shop tools' wait_for_payment polling. ChargedJuspay
scripts the polling side to report CHARGED so the settlement chain
(wait_for_payment -> local order status -> cart clear) is genuinely exercised.
"""
import os

import pytest

from app import catalog, orders
from app.agent import AgentSession
from app.db import init_db
from app.events import queue_for
from tests.fake_juspay import FakeJuspay

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get("GEMINI_API_KEY"), reason="needs GEMINI_API_KEY"),
]


class ChargedJuspay(FakeJuspay):
    """Polling fake that always reports CHARGED (simulates instant UPI payment)."""

    async def get_order_status(self, order_id: str) -> dict:
        return {"order_id": order_id, "status": "CHARGED"}


class FakeSettings:
    gemini_api_key = os.environ.get("GEMINI_API_KEY", "")
    gemini_model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    juspay_api_key = "x"
    juspay_merchant_id = "test_merchant"
    juspay_env = "sandbox"
    db_path = ""
    juspay_mcp_cmd = ""


async def _drain(session_id):
    events, q = [], queue_for(session_id)
    while not q.empty():
        events.append(q.get_nowait())
    return events


@pytest.fixture()
def conn(tmp_path):
    c = init_db(str(tmp_path / "t.db"))
    catalog.seed_products(c)
    yield c
    c.close()


async def test_upi_qr_purchase_flow(conn):
    sid = "itest_upi"
    agent = AgentSession(sid, conn, ChargedJuspay(), FakeSettings())

    await agent.run_turn("Add the Atomic Habits book to my cart and check out.")
    await _drain(sid)
    await agent.run_turn("Yes, I confirm the total. Pay via UPI QR please.")
    events = await _drain(sid)

    types = [e["type"] for e in events]
    assert "upi" in types, f"agent never showed UPI QR; events: {events}"
    local = orders.list_orders(conn, sid)
    assert local and local[0]["status"] == "CHARGED"
