import pytest

from app import cart, catalog
from app.db import init_db

SID = "sess1"


@pytest.fixture()
def conn(tmp_path):
    c = init_db(str(tmp_path / "test.db"))
    catalog.seed_products(c)
    yield c
    c.close()


def test_add_and_view(conn):
    cart.add_to_cart(conn, SID, "p01", 2)
    items = cart.view_cart(conn, SID)
    assert items == [{"product_id": "p01", "name": "Aurora Wireless Headphones",
                      "qty": 2, "unit_price_inr": 7999, "line_total_inr": 15998}]


def test_add_same_product_accumulates(conn):
    cart.add_to_cart(conn, SID, "p01", 1)
    cart.add_to_cart(conn, SID, "p01", 2)
    assert cart.view_cart(conn, SID)[0]["qty"] == 3


def test_add_unknown_product_raises(conn):
    with pytest.raises(ValueError, match="Unknown product"):
        cart.add_to_cart(conn, SID, "nope", 1)


def test_remove(conn):
    cart.add_to_cart(conn, SID, "p01", 1)
    cart.remove_from_cart(conn, SID, "p01")
    assert cart.view_cart(conn, SID) == []


def test_checkout_summary_creates_order(conn):
    cart.add_to_cart(conn, SID, "p01", 1)
    cart.add_to_cart(conn, SID, "p23", 2)
    s = cart.checkout_summary(conn, SID)
    assert s["total_inr"] == 7999 + 2 * 799
    assert s["order_id"].startswith("ord_")
    assert len(s["items"]) == 2


def test_checkout_summary_idempotent_until_cart_changes(conn):
    cart.add_to_cart(conn, SID, "p01", 1)
    first = cart.checkout_summary(conn, SID)
    assert cart.checkout_summary(conn, SID)["order_id"] == first["order_id"]
    cart.add_to_cart(conn, SID, "p23", 1)
    assert cart.checkout_summary(conn, SID)["order_id"] != first["order_id"]


def test_checkout_empty_cart_raises(conn):
    with pytest.raises(ValueError, match="empty"):
        cart.checkout_summary(conn, SID)


def test_add_invalid_qty_raises(conn):
    with pytest.raises(ValueError, match="qty must be >= 1"):
        cart.add_to_cart(conn, SID, "p01", 0)


def test_clear_cart(conn):
    cart.add_to_cart(conn, SID, "p01", 1)
    cart.clear_cart(conn, SID)
    assert cart.view_cart(conn, SID) == []


def test_checkout_after_status_change_mints_new_order(conn):
    cart.add_to_cart(conn, SID, "p01", 1)
    first = cart.checkout_summary(conn, SID)["order_id"]
    conn.execute("UPDATE orders SET status = 'CHARGED' WHERE order_id = ?", (first,))
    conn.commit()
    assert cart.checkout_summary(conn, SID)["order_id"] != first
