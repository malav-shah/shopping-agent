import pytest

from app import catalog
from app.db import init_db


@pytest.fixture()
def conn(tmp_path):
    c = init_db(str(tmp_path / "test.db"))
    catalog.seed_products(c)
    yield c
    c.close()


def test_seed_loads_products(conn):
    assert len(catalog.search_products(conn, "")) >= 20


def test_search_by_name(conn):
    results = catalog.search_products(conn, "headphones")
    assert results and all("headphone" in r["name"].lower() for r in results)


def test_search_by_category_and_max_price(conn):
    results = catalog.search_products(conn, "", category="fitness", max_price=2000)
    assert results
    assert all(r["category"] == "fitness" and r["price_inr"] <= 2000 for r in results)


def test_get_product(conn):
    pid = catalog.search_products(conn, "headphones")[0]["id"]
    p = catalog.get_product(conn, pid)
    assert p["id"] == pid and p["price_inr"] > 0


def test_get_product_missing_returns_none(conn):
    assert catalog.get_product(conn, "nope") is None


def test_seed_is_idempotent(conn):
    before = len(catalog.search_products(conn, ""))
    catalog.seed_products(conn)
    assert len(catalog.search_products(conn, "")) == before


def test_filtered_search_caps_at_10(conn):
    results = catalog.search_products(conn, "", max_price=10000)
    assert len(results) == 10


def test_search_tokenized_and_match(conn):
    # every token must match somewhere; extra generic words don't kill the search
    results = catalog.search_products(conn, "Atomic Habits book")
    assert [r["id"] for r in results] == ["p23"]
    assert catalog.search_products(conn, "atomic nonexistentword") == []
