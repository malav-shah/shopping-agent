import pytest

from app import cart, catalog, orders
from app.db import init_db

SID = "sess1"


@pytest.fixture()
def conn(tmp_path):
    c = init_db(str(tmp_path / "test.db"))
    catalog.seed_products(c)
    cart.add_to_cart(c, SID, "p01", 1)
    yield c
    c.close()


def _make_order(conn):
    return cart.checkout_summary(conn, SID)["order_id"]


def test_get_order(conn):
    oid = _make_order(conn)
    o = orders.get_order(conn, oid)
    assert o["status"] == "created" and o["amount_inr"] == 7999


def test_record_payment_result_and_status(conn):
    oid = _make_order(conn)
    orders.record_payment_result(conn, oid, method="card", txn_id="txn_1",
                                 result={"status": "PENDING_VBV"})
    orders.set_status(conn, oid, "CHARGED")
    o = orders.get_order(conn, oid)
    assert o["status"] == "CHARGED"
    assert o["txn_id"] == "txn_1"
    assert o["payment_method"] == "card"
    assert orders.get_payment_result(conn, oid)["result"]["status"] == "PENDING_VBV"


def test_list_orders_scoped_to_session(conn):
    oid = _make_order(conn)
    cart.add_to_cart(conn, "other", "p23", 1)
    cart.checkout_summary(conn, "other")
    mine = orders.list_orders(conn, SID)
    assert [o["order_id"] for o in mine] == [oid]


def test_refundable_requires_charged(conn):
    oid = _make_order(conn)
    assert not orders.is_refundable(conn, oid)
    orders.set_status(conn, oid, "CHARGED")
    assert orders.is_refundable(conn, oid)


def test_get_order_missing_returns_none(conn):
    assert orders.get_order(conn, "ord_missing") is None


def test_default_customer_id_roundtrip(conn):
    assert orders.get_default_customer_id(conn) is None
    orders.set_default_customer_id(conn, "cust_1")
    assert orders.get_default_customer_id(conn) == "cust_1"
    orders.set_default_customer_id(conn, "cust_2")
    assert orders.get_default_customer_id(conn) == "cust_2"


def test_set_status_unknown_order_raises(conn):
    with pytest.raises(ValueError, match="Unknown order"):
        orders.set_status(conn, "ord_missing", "CHARGED")


def test_get_payment_result_none_when_no_txn(conn):
    oid = _make_order(conn)
    assert orders.get_payment_result(conn, oid) is None


def test_get_payment_result_exposes_order_status(conn):
    oid = _make_order(conn)
    orders.record_payment_result(conn, oid, method="card", txn_id="t1", result={"status": "PENDING_VBV"})
    assert orders.get_payment_result(conn, oid)["order_status"] == "created"


def test_is_payable_cart_hash_and_status_rules(conn):
    first = _make_order(conn)
    assert orders.is_payable(conn, first, SID)
    assert not orders.is_payable(conn, first, "other")   # wrong session

    cart.add_to_cart(conn, SID, "p23", 1)                # cart changed → first superseded
    assert not orders.is_payable(conn, first, SID)
    second = cart.checkout_summary(conn, SID)["order_id"]
    assert orders.is_payable(conn, second, SID)

    orders.set_status(conn, second, "AUTHORIZATION_FAILED")   # declined → retry allowed
    assert orders.is_payable(conn, second, SID)

    orders.set_status(conn, second, "CHARGED")           # paid → not payable
    assert not orders.is_payable(conn, second, SID)

    cart.remove_from_cart(conn, SID, "p23")              # cart reverted → first current again
    assert orders.is_payable(conn, first, SID)           # matches checkout_summary reuse
