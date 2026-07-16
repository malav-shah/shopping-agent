import pytest
from httpx import ASGITransport, AsyncClient

from app import cart, catalog, orders
from app.db import init_db
from app.main import create_app
from tests.fake_juspay import FakeJuspay

SID = "sess1"


@pytest.fixture()
async def client_and_fake(tmp_path):
    conn = init_db(str(tmp_path / "test.db"))
    catalog.seed_products(conn)
    fake = FakeJuspay()
    app = create_app(conn=conn, juspay=fake, settings=None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c, conn, fake
    conn.close()


def _order(conn):
    cart.add_to_cart(conn, SID, "p01", 1)
    return cart.checkout_summary(conn, SID)["order_id"]


CARD = {"card_number": "4242424242424242", "card_exp_month": "12",
        "card_exp_year": "30", "card_security_code": "123", "name_on_card": "Test User"}


async def test_pay_card_new_card_success(client_and_fake):
    client, conn, fake = client_and_fake
    oid = _order(conn)
    r = await client.post("/pay/card", json={"session_id": SID, "order_id": oid, "card": CARD})
    assert r.status_code == 200
    body = r.json()
    assert body["submitted"] is True and body["order_id"] == oid
    tools_called = [t for t, _ in fake.calls]
    assert "create_order_juspay" in tools_called and "create_txn_juspay" in tools_called
    # raw PAN reached the fake juspay client, and only there
    txn_args = dict(fake.calls)["create_txn_juspay"]
    assert txn_args["card_number"] == CARD["card_number"]
    # reconciled schema: dotted order.* keys, string amount, merchant_id present
    assert txn_args["order.order_id"] == oid
    assert txn_args["order.amount"] == "7999.00"
    assert txn_args["payment_method_type"] == "CARD"
    assert "merchant_id" in txn_args
    order_args = dict(fake.calls)["create_order_juspay"]
    assert order_args["amount"] == "7999.00"
    assert order_args["customer_email"] and order_args["customer_phone"] and order_args["return_url"]
    rec = orders.get_payment_result(conn, oid)
    assert rec is not None and rec["txn_id"] == f"txn_{oid}"


async def test_pay_card_saved_card_uses_token(client_and_fake):
    client, conn, fake = client_and_fake
    oid = _order(conn)
    r = await client.post("/pay/card", json={
        "session_id": SID, "order_id": oid,
        "card": {"card_token": "tok_abc", "card_security_code": "123"}})
    assert r.status_code == 200
    assert dict(fake.calls)["create_txn_juspay"]["card_token"] == "tok_abc"


async def test_pay_card_mcp_error_returns_502(client_and_fake):
    client, conn, fake = client_and_fake
    oid = _order(conn)
    fake.error_on_tool = "create_txn_juspay"
    r = await client.post("/pay/card", json={"session_id": SID, "order_id": oid, "card": CARD})
    assert r.status_code == 502
    assert orders.get_payment_result(conn, oid) is not None  # still recorded locally


async def test_pay_card_wrong_session_404(client_and_fake):
    client, conn, fake = client_and_fake
    oid = _order(conn)
    r = await client.post("/pay/card", json={"session_id": "other", "order_id": oid, "card": CARD})
    assert r.status_code == 404


async def test_pay_card_unknown_order_404(client_and_fake):
    client, conn, fake = client_and_fake
    r = await client.post("/pay/card", json={"session_id": SID, "order_id": "ord_nope", "card": CARD})
    assert r.status_code == 404


async def test_orders_endpoint(client_and_fake):
    client, conn, fake = client_and_fake
    oid = _order(conn)
    r = await client.get("/orders", params={"session_id": SID})
    assert r.status_code == 200
    assert r.json()[0]["order_id"] == oid


async def test_pay_card_superseded_order_409(client_and_fake):
    client, conn, fake = client_and_fake
    first = _order(conn)
    cart.add_to_cart(conn, SID, "p23", 1)
    cart.checkout_summary(conn, SID)  # supersedes first
    r = await client.post("/pay/card", json={"session_id": SID, "order_id": first, "card": CARD})
    assert r.status_code == 409


async def test_pay_card_charged_order_409(client_and_fake):
    client, conn, fake = client_and_fake
    oid = _order(conn)
    orders.set_status(conn, oid, "CHARGED")
    r = await client.post("/pay/card", json={"session_id": SID, "order_id": oid, "card": CARD})
    assert r.status_code == 409


async def test_pay_card_retry_after_decline_allowed(client_and_fake):
    client, conn, fake = client_and_fake
    oid = _order(conn)
    orders.set_status(conn, oid, "AUTHORIZATION_FAILED")
    r = await client.post("/pay/card", json={"session_id": SID, "order_id": oid, "card": CARD})
    assert r.status_code == 200
