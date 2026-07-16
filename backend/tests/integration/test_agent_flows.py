"""End-to-end agent loop against the fake juspay MCP server.
Needs ANTHROPIC_API_KEY + claude CLI; skipped otherwise. Run:
    uv run pytest tests/integration -m integration -v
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
    agent = AgentSession(sid, conn, FakeJuspay(), FakeSettings(), juspay_mcp_config=FAKE_MCP)

    await agent.run_turn("Add the Atomic Habits book to my cart and check out.")
    await _drain(sid)
    await agent.run_turn("Yes, I confirm the total. Pay via UPI QR please.")
    events = await _drain(sid)

    types = [e["type"] for e in events]
    assert "upi" in types, f"agent never showed UPI QR; events: {types}"
    local = orders.list_orders(conn, sid)
    assert local and local[0]["status"] in ("CHARGED", "created")
