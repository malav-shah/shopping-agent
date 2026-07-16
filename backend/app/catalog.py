"""Product catalog: seeding and search."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SEED_PATH = Path(__file__).resolve().parents[1] / "seed" / "products.json"


def seed_products(conn: sqlite3.Connection, seed_path: Path = SEED_PATH) -> None:
    products = json.loads(seed_path.read_text())
    conn.executemany(
        "INSERT OR IGNORE INTO products (id, name, description, category, price_inr, emoji) "
        "VALUES (:id, :name, :description, :category, :price_inr, :emoji)",
        products,
    )
    conn.commit()


def search_products(
    conn: sqlite3.Connection,
    query: str,
    category: str | None = None,
    max_price: int | None = None,
) -> list[dict]:
    sql = "SELECT * FROM products WHERE 1=1"
    params: list = []
    # Tokenized AND-match: every word must appear somewhere in name/description/
    # category ("Atomic Habits book" still finds the book; full-phrase LIKE wouldn't).
    for token in query.split():
        sql += " AND (name LIKE ? OR description LIKE ? OR category LIKE ?)"
        like = f"%{token}%"
        params += [like, like, like]
    if category:
        sql += " AND category = ?"
        params.append(category)
    if max_price is not None:
        sql += " AND price_inr <= ?"
        params.append(max_price)
    sql += " ORDER BY price_inr"
    if query or category or max_price is not None:
        sql += " LIMIT 10"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_product(conn: sqlite3.Connection, product_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    return dict(row) if row else None
