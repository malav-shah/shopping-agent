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
    await fake.call("create_order_juspay", {"order_id": oid})
    await fake.call("create_txn_juspay", {"order_id": oid})
    result = _payload(await tools["wait_for_payment"].handler({"order_id": oid, "timeout_s": 5}))
    assert result["status"] == "CHARGED"


async def test_schema_marks_optional_params(tools):
    # request_card_entry must not require card_token; search must not require category
    assert "card_token" not in tools["request_card_entry"].input_schema.get("required", [])
    assert tools["search_products"].input_schema.get("required") == ["query"]


async def test_wait_for_payment_failure_does_not_clear_cart(tools):
    await tools["add_to_cart"].handler({"product_id": "p01", "qty": 1})
    summary = _payload(await tools["checkout_summary"].handler({}))
    oid = summary["order_id"]
    fake = tools["_juspay"]
    fake.fail_next_txn = True
    await fake.call("create_order_juspay", {"order_id": oid})
    await fake.call("create_txn_juspay", {"order_id": oid})
    result = _payload(await tools["wait_for_payment"].handler({"order_id": oid, "timeout_s": 5}))
    assert result["status"] == "AUTHORIZATION_FAILED"
    cart_items = _payload(await tools["view_cart"].handler({}))
    assert cart_items  # cart NOT cleared on failure


async def test_wait_for_payment_pending_does_not_overwrite_created(tools):
    await tools["add_to_cart"].handler({"product_id": "p01", "qty": 1})
    summary = _payload(await tools["checkout_summary"].handler({}))
    oid = summary["order_id"]
    # FakeJuspay returns NEW (non-terminal) for an order never charged
    await tools["_juspay"].call("create_order_juspay", {"order_id": oid})
    result = _payload(await tools["wait_for_payment"].handler({"order_id": oid, "timeout_s": 1}))
    assert result["status"] == "NEW"
    # idempotency preserved: same order id on re-checkout
    assert _payload(await tools["checkout_summary"].handler({}))["order_id"] == oid


async def test_wait_for_payment_unknown_order_returns_error(tools):
    result = _payload(await tools["wait_for_payment"].handler({"order_id": "ord_nope"}))
    assert result["error"] == "unknown order"
