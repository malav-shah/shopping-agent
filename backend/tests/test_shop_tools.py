import json

import pytest

from app import catalog
from app.db import init_db
from app.events import queue_for
from app.shop_tools import make_shop_tools
from tests.fake_juspay import FakeJuspay

SID = "sess1"


@pytest.fixture()
def tools(tmp_path):
    conn = init_db(str(tmp_path / "test.db"))
    catalog.seed_products(conn)
    q = queue_for(SID)
    while not q.empty():
        q.get_nowait()
    yield make_shop_tools(SID, conn, FakeJuspay())
    conn.close()


def _payload(result: dict) -> dict:
    return json.loads(result["content"][0]["text"])


async def test_search_products_returns_json_and_pushes_ui_event(tools):
    result = await tools["search_products"].handler({"query": "headphones"})
    products = _payload(result)
    assert products and products[0]["name"].endswith("Headphones")
    event = queue_for(SID).get_nowait()
    assert event["type"] == "products"


async def test_cart_roundtrip(tools):
    await tools["add_to_cart"].handler({"product_id": "p01", "qty": 1})
    result = await tools["view_cart"].handler({})
    assert _payload(result)[0]["product_id"] == "p01"


async def test_request_card_entry_pushes_form_event(tools):
    result = await tools["request_card_entry"].handler({"order_id": "ord_x"})
    assert _payload(result)["shown"] is True
    while True:  # skip cart events, find the card_form event
        event = queue_for(SID).get_nowait()
        if event["type"] == "card_form":
            break
    assert event["order_id"] == "ord_x" and event["mode"] == "full"


async def test_wait_for_payment_updates_local_order(tools, tmp_path):
    await tools["add_to_cart"].handler({"product_id": "p01", "qty": 1})
    summary = _payload(await tools["checkout_summary"].handler({}))
    oid = summary["order_id"]
    fake = tools["_juspay"]
    await fake.call("create_order", {"order_id": oid})
    await fake.call("create_txn", {"order_id": oid})
    result = _payload(await tools["wait_for_payment"].handler({"order_id": oid, "timeout_s": 5}))
    assert result["status"] == "CHARGED"
