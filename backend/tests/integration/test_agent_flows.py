"""End-to-end agent loop against the fake juspay MCP server.
Needs ANTHROPIC_API_KEY + claude CLI; skipped otherwise. Run:
    uv run pytest tests/integration -m integration -v

Two fakes with disjoint state back this test:
- fake_juspay_mcp.py runs as a stdio subprocess and serves the agent's direct
  mcp__juspay__* tool calls (create_order, upi_intent, ...).
- The in-process ChargedJuspay (a FakeJuspay) backs the shop tools' wait_for_payment
  polling. It never sees the stdio server's orders, so it is scripted to always
  report CHARGED — otherwise settlement could never be observed locally.
"""
import os
import sys
from pathlib import Path

import pytest

from app import catalog, orders
from app.agent import AgentSession
from app.db import init_db
from app.events import queue_for
from tests.fake_juspay import FakeJuspay

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="needs ANTHROPIC_API_KEY"),
]

FAKE_MCP = {
    "type": "stdio",
    "command": sys.executable,
    "args": [str(Path(__file__).parent / "fake_juspay_mcp.py")],
}


class ChargedJuspay(FakeJuspay):
    """Polling fake for wait_for_payment: always reports CHARGED, since the real
    payment state lives in the stdio fake server's process, not here."""

    async def get_order_status(self, order_id: str) -> dict:
        return {"order_id": order_id, "status": "CHARGED"}


class FakeSettings:
    anthropic_api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    juspay_api_key = "x"
    juspay_merchant_id = "x"
    juspay_env = "sandbox"
    db_path = ""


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
    agent = AgentSession(sid, conn, ChargedJuspay(), FakeSettings(), juspay_mcp_config=FAKE_MCP)

    try:
        await agent.run_turn("Add the Atomic Habits book to my cart and check out.")
        await _drain(sid)
        await agent.run_turn("Yes, I confirm the total. Pay via UPI QR please.")
        events = await _drain(sid)
    finally:
        if agent.connected:
            await agent.client.disconnect()

    types = [e["type"] for e in events]
    assert "upi" in types, f"agent never showed UPI QR; events: {events}"
    local = orders.list_orders(conn, sid)
    assert local and local[0]["status"] == "CHARGED"
