"""Tests for the /chat SSE endpoint: framing, stale-event drain, and the
per-session turn lock. AgentSession is monkeypatched so no live model is needed."""
import asyncio

import pytest
from httpx import ASGITransport, AsyncClient

from app import catalog, events
from app.agent import AgentSession
from app.db import init_db
from app.events import push
from app.main import create_app
from tests.fake_juspay import FakeJuspay

SID = "chat_sess"


@pytest.fixture()
async def client(tmp_path, monkeypatch):
    # asyncio.Queue binds to the loop it's first used on; each test gets a
    # fresh loop, so reset the module-level registry between tests.
    events._queues.clear()
    conn = init_db(str(tmp_path / "test.db"))
    catalog.seed_products(conn)

    def fake_init(self, session_id, conn, juspay, settings, juspay_mcp_config=None):
        self.session_id = session_id
        self.lock = asyncio.Lock()

    async def fake_run_turn(self, user_message):
        push(self.session_id, {"type": "text", "text": f"echo: {user_message}"})
        push(self.session_id, {"type": "done"})

    monkeypatch.setattr(AgentSession, "__init__", fake_init)
    monkeypatch.setattr(AgentSession, "run_turn", fake_run_turn)
    app = create_app(conn=conn, juspay=FakeJuspay(), settings=None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c
    conn.close()


async def test_chat_streams_text_then_done(client):
    async with client.stream("POST", "/chat", json={"session_id": SID, "message": "hi"}) as r:
        assert r.status_code == 200
        body = ""
        async for chunk in r.aiter_text():
            body += chunk
    assert '"echo: hi"' in body and '"done"' in body


async def test_chat_drains_stale_events(client):
    push(SID, {"type": "text", "text": "stale"})
    push(SID, {"type": "done"})
    async with client.stream("POST", "/chat", json={"session_id": SID, "message": "fresh"}) as r:
        body = ""
        async for chunk in r.aiter_text():
            body += chunk
    assert "stale" not in body and "echo: fresh" in body


async def test_chat_concurrent_same_session_409(client, monkeypatch):
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_run_turn(self, user_message):
        started.set()
        await release.wait()
        push(self.session_id, {"type": "done"})

    monkeypatch.setattr(AgentSession, "run_turn", slow_run_turn)

    async def first():
        async with client.stream("POST", "/chat", json={"session_id": SID, "message": "a"}) as r:
            async for _ in r.aiter_text():
                pass

    t = asyncio.create_task(first())
    await started.wait()
    r2 = await client.post("/chat", json={"session_id": SID, "message": "b"})
    assert r2.status_code == 409
    release.set()
    await t
