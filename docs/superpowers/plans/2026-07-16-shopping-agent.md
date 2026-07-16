# Shopping Agent with Juspay MCP Payments — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A chat-first shopping agent (FastAPI backend + React chat UI) that searches a mock catalog, builds a cart, and executes sandbox payments (new card / saved card / UPI intent / UPI QR) via the official juspay-mcp server, with order status tracking and refunds.

**Architecture:** The backend runs one Claude Agent SDK session per chat session, with two MCP tool sources: the external `juspay-mcp` Docker server (payments) and an in-process "shop" MCP server (catalog/cart/orders/UI events). Structured UI events (product cards, payment forms, QR codes) flow from tool handlers through a per-session event queue into the `/chat` SSE stream. Raw card data bypasses the LLM entirely via `POST /pay/card`, which uses the backend's own MCP client connection to juspay-mcp.

**Tech Stack:** Python 3.11+, FastAPI, `claude-agent-sdk`, `mcp` (python SDK), SQLite (stdlib `sqlite3`), pytest + pytest-asyncio; React 18 + Vite + TypeScript, `qrcode.react`.

**Spec:** `docs/superpowers/specs/2026-07-16-shopping-agent-design.md`

**Prerequisites (must exist before Task 8 can be verified end-to-end):**
- `ANTHROPIC_API_KEY` in env.
- Claude Code CLI installed (`npm install -g @anthropic-ai/claude-code`) — required by `claude-agent-sdk`.
- Docker running locally; Juspay sandbox credentials (`JUSPAY_API_KEY`, `JUSPAY_MERCHANT_ID`) from `sandbox.portal.juspay.in/selfSignUp`. Tasks 1–7 and all unit tests run without any of these.

---

## File structure

```
shopping-agent/
├── backend/
│   ├── pyproject.toml
│   ├── .env.example
│   ├── seed/products.json          # 24-item mock catalog
│   ├── scripts/dump_juspay_tools.py# dumps juspay-mcp tool schemas (manual verification)
│   ├── app/
│   │   ├── __init__.py
│   │   ├── config.py               # settings + sandbox-only guard
│   │   ├── db.py                   # sqlite schema + connection helpers
│   │   ├── catalog.py              # product search/get + seeding
│   │   ├── cart.py                 # cart ops + idempotent checkout summary
│   │   ├── orders.py               # local order records + payment results
│   │   ├── events.py               # per-session UI event queues
│   │   ├── juspay_client.py        # backend-side MCP client to juspay-mcp
│   │   ├── shop_tools.py           # in-process SDK MCP server (per-session factory)
│   │   ├── agent.py                # agent sessions, options, system prompt
│   │   └── main.py                 # FastAPI app: /chat SSE, /pay/card, /orders
│   └── tests/
│       ├── conftest.py
│       ├── test_config.py
│       ├── test_catalog.py
│       ├── test_cart.py
│       ├── test_orders.py
│       ├── test_pay_card.py
│       ├── fake_juspay.py          # fake JuspayClient for unit tests
│       └── integration/
│           ├── fake_juspay_mcp.py  # real stdio MCP server faking juspay tools
│           └── test_agent_flows.py # agent-loop test (needs ANTHROPIC_API_KEY, opt-in)
├── frontend/
│   ├── package.json / vite config (scaffolded)
│   └── src/
│       ├── main.tsx, App.tsx, api.ts, types.ts, index.css
│       └── components/
│           ├── MessageList.tsx     # chat transcript incl. structured cards
│           ├── ProductCards.tsx
│           ├── CartView.tsx
│           ├── PaymentPicker.tsx
│           ├── CardForm.tsx        # full card + CVV-only modes → POST /pay/card
│           ├── UpiPay.tsx          # intent deep-link button / QR code
│           └── OrderStatusChip.tsx
└── docs/superpowers/{specs,plans}/
```

Each backend module has one responsibility and is unit-testable without FastAPI or the SDK. `shop_tools.py` is a thin adapter layer: no business logic, only wiring catalog/cart/orders/events into MCP tools.

---

### Task 1: Backend scaffold + sandbox-only config guard

**Files:**
- Create: `backend/pyproject.toml`, `backend/.env.example`, `backend/app/__init__.py`, `backend/app/config.py`
- Test: `backend/tests/test_config.py`
- Create: `.gitignore` (repo root)

- [ ] **Step 1: Write scaffold files**

`backend/pyproject.toml`:

```toml
[project]
name = "shopping-agent-backend"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.30",
    "claude-agent-sdk>=0.1.0",
    "mcp>=1.9",
    "python-dotenv>=1.0",
]

[dependency-groups]
dev = [
    "pytest>=8",
    "pytest-asyncio>=0.24",
    "httpx>=0.27",
]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
markers = ["integration: requires ANTHROPIC_API_KEY and network"]
```

`.gitignore` (repo root):

```
__pycache__/
*.pyc
.venv/
node_modules/
dist/
.env
*.db
.pytest_cache/
uv.lock
package-lock.json
```

`backend/.env.example`:

```
ANTHROPIC_API_KEY=sk-ant-...
JUSPAY_API_KEY=your_sandbox_api_key
JUSPAY_MERCHANT_ID=your_merchant_id
JUSPAY_ENV=sandbox
SHOPPING_AGENT_DB=shopping_agent.db
```

`backend/app/__init__.py`: empty file.

- [ ] **Step 2: Write the failing config test**

`backend/tests/test_config.py`:

```python
import pytest

from app.config import ConfigError, load_settings

GOOD_ENV = {
    "ANTHROPIC_API_KEY": "sk-ant-test",
    "JUSPAY_API_KEY": "jp_key",
    "JUSPAY_MERCHANT_ID": "jp_merchant",
    "JUSPAY_ENV": "sandbox",
}


def test_load_settings_happy_path():
    s = load_settings(GOOD_ENV)
    assert s.juspay_api_key == "jp_key"
    assert s.juspay_merchant_id == "jp_merchant"
    assert s.juspay_env == "sandbox"
    assert s.db_path == "shopping_agent.db"  # default


def test_rejects_non_sandbox_env():
    env = {**GOOD_ENV, "JUSPAY_ENV": "production"}
    with pytest.raises(ConfigError, match="sandbox"):
        load_settings(env)


def test_defaults_to_sandbox_when_unset():
    env = {k: v for k, v in GOOD_ENV.items() if k != "JUSPAY_ENV"}
    assert load_settings(env).juspay_env == "sandbox"


def test_missing_credentials_raise():
    env = {k: v for k, v in GOOD_ENV.items() if k != "JUSPAY_API_KEY"}
    with pytest.raises(ConfigError, match="JUSPAY_API_KEY"):
        load_settings(env)
```

`backend/tests/conftest.py`:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd backend && uv sync && uv run pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.config'`

- [ ] **Step 4: Implement `app/config.py`**

```python
"""Settings loading with a hard sandbox-only guard."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str
    juspay_api_key: str
    juspay_merchant_id: str
    juspay_env: str
    db_path: str


def load_settings(env: Mapping[str, str]) -> Settings:
    juspay_env = env.get("JUSPAY_ENV", "sandbox")
    if juspay_env != "sandbox":
        raise ConfigError(
            "This prototype only runs against the Juspay sandbox. "
            f"JUSPAY_ENV must be 'sandbox', got '{juspay_env}'."
        )
    missing = [k for k in ("ANTHROPIC_API_KEY", "JUSPAY_API_KEY", "JUSPAY_MERCHANT_ID") if not env.get(k)]
    if missing:
        raise ConfigError(f"Missing required env vars: {', '.join(missing)}")
    return Settings(
        anthropic_api_key=env["ANTHROPIC_API_KEY"],
        juspay_api_key=env["JUSPAY_API_KEY"],
        juspay_merchant_id=env["JUSPAY_MERCHANT_ID"],
        juspay_env=juspay_env,
        db_path=env.get("SHOPPING_AGENT_DB", "shopping_agent.db"),
    )
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_config.py -v`
Expected: 4 passed

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "feat: backend scaffold with sandbox-only config guard"
```

---

### Task 2: SQLite schema + product catalog

**Files:**
- Create: `backend/app/db.py`, `backend/app/catalog.py`, `backend/seed/products.json`
- Test: `backend/tests/test_catalog.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_catalog.py`:

```python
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
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_catalog.py -v`
Expected: FAIL — `ModuleNotFoundError` / `ImportError`

- [ ] **Step 3: Implement `app/db.py`**

```python
"""SQLite connection + schema. One connection per app; check_same_thread=False
because FastAPI handlers and tool handlers share it on one event loop."""
from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    price_inr INTEGER NOT NULL,
    emoji TEXT NOT NULL DEFAULT '🛍️'
);
CREATE TABLE IF NOT EXISTS cart_items (
    session_id TEXT NOT NULL,
    product_id TEXT NOT NULL REFERENCES products(id),
    qty INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (session_id, product_id)
);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    items_json TEXT NOT NULL,
    amount_inr INTEGER NOT NULL,
    cart_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'created',
    payment_method TEXT,
    txn_id TEXT,
    txn_result_json TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def init_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn
```

- [ ] **Step 4: Create `backend/seed/products.json`** (24 items, one per line)

```json
[
{"id":"p01","name":"Aurora Wireless Headphones","description":"Over-ear ANC wireless headphones, 40h battery","category":"electronics","price_inr":7999,"emoji":"🎧"},
{"id":"p02","name":"Pulse Wired Headphones","description":"Studio wired headphones with detachable cable","category":"electronics","price_inr":2499,"emoji":"🎧"},
{"id":"p03","name":"Nimbus Bluetooth Speaker","description":"Portable waterproof speaker, 12h playtime","category":"electronics","price_inr":3499,"emoji":"🔊"},
{"id":"p04","name":"Volt 20W Charger","description":"USB-C fast charger with cable","category":"electronics","price_inr":999,"emoji":"🔌"},
{"id":"p05","name":"Pixelbook Sleeve 13\"","description":"Padded laptop sleeve, water resistant","category":"electronics","price_inr":1299,"emoji":"💼"},
{"id":"p06","name":"Trailblazer Running Shoes","description":"Lightweight cushioned running shoes","category":"fitness","price_inr":4599,"emoji":"👟"},
{"id":"p07","name":"FlexFit Yoga Mat","description":"6mm non-slip TPE yoga mat","category":"fitness","price_inr":1499,"emoji":"🧘"},
{"id":"p08","name":"IronGrip Dumbbells 5kg Pair","description":"Neoprene coated dumbbells","category":"fitness","price_inr":1899,"emoji":"🏋️"},
{"id":"p09","name":"HydraFlow Bottle 1L","description":"Insulated steel bottle, 24h cold","category":"fitness","price_inr":899,"emoji":"🥤"},
{"id":"p10","name":"StrideBand Fitness Tracker","description":"HR + sleep tracking, 7-day battery","category":"fitness","price_inr":2999,"emoji":"⌚"},
{"id":"p11","name":"Linen Crew T-Shirt","description":"Breathable linen-cotton tee","category":"fashion","price_inr":1199,"emoji":"👕"},
{"id":"p12","name":"Denim Slim Jeans","description":"Stretch slim-fit jeans","category":"fashion","price_inr":2299,"emoji":"👖"},
{"id":"p13","name":"Monsoon Windcheater","description":"Packable water-repellent jacket","category":"fashion","price_inr":1999,"emoji":"🧥"},
{"id":"p14","name":"Canvas Sneakers","description":"Classic low-top canvas sneakers","category":"fashion","price_inr":1599,"emoji":"👟"},
{"id":"p15","name":"Aviator Sunglasses","description":"UV400 polarized aviators","category":"fashion","price_inr":1399,"emoji":"🕶️"},
{"id":"p16","name":"Ember Pour-Over Kettle","description":"Gooseneck kettle with thermometer","category":"home","price_inr":2799,"emoji":"☕"},
{"id":"p17","name":"Cloud Memory Pillow","description":"Memory foam pillow, cooling cover","category":"home","price_inr":1299,"emoji":"🛏️"},
{"id":"p18","name":"Lumen Desk Lamp","description":"Dimmable LED lamp with USB port","category":"home","price_inr":1799,"emoji":"💡"},
{"id":"p19","name":"TerraCotta Planter Set","description":"Set of 3 terracotta planters","category":"home","price_inr":999,"emoji":"🪴"},
{"id":"p20","name":"Chef's Knife 8\"","description":"High-carbon stainless chef knife","category":"home","price_inr":2199,"emoji":"🔪"},
{"id":"p21","name":"The Pragmatic Programmer","description":"20th anniversary edition, paperback","category":"books","price_inr":1650,"emoji":"📚"},
{"id":"p22","name":"Designing Data-Intensive Applications","description":"Kleppmann, paperback","category":"books","price_inr":2450,"emoji":"📚"},
{"id":"p23","name":"Atomic Habits","description":"James Clear, hardcover","category":"books","price_inr":799,"emoji":"📚"},
{"id":"p24","name":"Deep Work","description":"Cal Newport, paperback","category":"books","price_inr":499,"emoji":"📚"}
]
```

- [ ] **Step 5: Implement `app/catalog.py`**

```python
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
    if query:
        sql += " AND (name LIKE ? OR description LIKE ? OR category LIKE ?)"
        like = f"%{query}%"
        params += [like, like, like]
    if category:
        sql += " AND category = ?"
        params.append(category)
    if max_price is not None:
        sql += " AND price_inr <= ?"
        params.append(max_price)
    sql += " ORDER BY price_inr LIMIT 10"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_product(conn: sqlite3.Connection, product_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    return dict(row) if row else None
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest tests/test_catalog.py -v`
Expected: 6 passed

- [ ] **Step 7: Commit**

```bash
git add -A && git commit -m "feat: sqlite schema and seeded product catalog"
```

---

### Task 3: Cart operations + idempotent checkout summary

**Files:**
- Create: `backend/app/cart.py`
- Test: `backend/tests/test_cart.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_cart.py`:

```python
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
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_cart.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.cart'`

- [ ] **Step 3: Implement `app/cart.py`**

```python
"""Cart operations and idempotent checkout summaries.

checkout_summary mints the local order ID, which is also used as the Juspay
order_id. Re-calling it with an unchanged cart returns the same 'created'
order (idempotency guardrail from the spec).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid

from app.catalog import get_product


def add_to_cart(conn: sqlite3.Connection, session_id: str, product_id: str, qty: int = 1) -> None:
    if get_product(conn, product_id) is None:
        raise ValueError(f"Unknown product: {product_id}")
    conn.execute(
        "INSERT INTO cart_items (session_id, product_id, qty) VALUES (?, ?, ?) "
        "ON CONFLICT(session_id, product_id) DO UPDATE SET qty = qty + excluded.qty",
        (session_id, product_id, qty),
    )
    conn.commit()


def remove_from_cart(conn: sqlite3.Connection, session_id: str, product_id: str) -> None:
    conn.execute(
        "DELETE FROM cart_items WHERE session_id = ? AND product_id = ?",
        (session_id, product_id),
    )
    conn.commit()


def view_cart(conn: sqlite3.Connection, session_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT c.product_id, p.name, c.qty, p.price_inr AS unit_price_inr, "
        "c.qty * p.price_inr AS line_total_inr "
        "FROM cart_items c JOIN products p ON p.id = c.product_id "
        "WHERE c.session_id = ? ORDER BY p.name",
        (session_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def clear_cart(conn: sqlite3.Connection, session_id: str) -> None:
    conn.execute("DELETE FROM cart_items WHERE session_id = ?", (session_id,))
    conn.commit()


def _cart_hash(items: list[dict]) -> str:
    canonical = sorted((i["product_id"], i["qty"]) for i in items)
    return hashlib.sha256(json.dumps(canonical).encode()).hexdigest()[:16]


def checkout_summary(conn: sqlite3.Connection, session_id: str) -> dict:
    items = view_cart(conn, session_id)
    if not items:
        raise ValueError("Cart is empty")
    total = sum(i["line_total_inr"] for i in items)
    chash = _cart_hash(items)

    existing = conn.execute(
        "SELECT order_id FROM orders WHERE session_id = ? AND cart_hash = ? AND status = 'created'",
        (session_id, chash),
    ).fetchone()
    if existing:
        order_id = existing["order_id"]
    else:
        order_id = "ord_" + uuid.uuid4().hex[:12]
        conn.execute(
            "INSERT INTO orders (order_id, session_id, items_json, amount_inr, cart_hash) "
            "VALUES (?, ?, ?, ?, ?)",
            (order_id, session_id, json.dumps(items), total, chash),
        )
        conn.commit()
    return {"order_id": order_id, "items": items, "total_inr": total}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cart.py -v`
Expected: 7 passed

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: cart operations with idempotent checkout summary"
```

---

### Task 4: Local orders store + payment results

**Files:**
- Create: `backend/app/orders.py`
- Test: `backend/tests/test_orders.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_orders.py`:

```python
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
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_orders.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.orders'`

- [ ] **Step 3: Implement `app/orders.py`**

```python
"""Local order records: status transitions, payment results, refundability."""
from __future__ import annotations

import json
import sqlite3


def get_order(conn: sqlite3.Connection, order_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if not row:
        return None
    o = dict(row)
    o["items"] = json.loads(o.pop("items_json"))
    return o


def list_orders(conn: sqlite3.Connection, session_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT order_id FROM orders WHERE session_id = ? ORDER BY created_at DESC",
        (session_id,),
    ).fetchall()
    return [get_order(conn, r["order_id"]) for r in rows]


def set_status(conn: sqlite3.Connection, order_id: str, status: str) -> None:
    conn.execute("UPDATE orders SET status = ? WHERE order_id = ?", (status, order_id))
    conn.commit()


def record_payment_result(
    conn: sqlite3.Connection, order_id: str, method: str, txn_id: str | None, result: dict
) -> None:
    conn.execute(
        "UPDATE orders SET payment_method = ?, txn_id = ?, txn_result_json = ? WHERE order_id = ?",
        (method, txn_id, json.dumps(result), order_id),
    )
    conn.commit()


def get_payment_result(conn: sqlite3.Connection, order_id: str) -> dict | None:
    o = get_order(conn, order_id)
    if not o or not o.get("txn_result_json"):
        return None
    return {
        "order_id": order_id,
        "method": o["payment_method"],
        "txn_id": o["txn_id"],
        "status": o["status"],
        "result": json.loads(o["txn_result_json"]),
    }


def is_refundable(conn: sqlite3.Connection, order_id: str) -> bool:
    o = get_order(conn, order_id)
    return bool(o and o["status"] == "CHARGED")


def get_default_customer_id(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT value FROM kv WHERE key = 'default_customer_id'").fetchone()
    return row["value"] if row else None


def set_default_customer_id(conn: sqlite3.Connection, customer_id: str) -> None:
    conn.execute(
        "INSERT INTO kv (key, value) VALUES ('default_customer_id', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (customer_id,),
    )
    conn.commit()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_orders.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: local orders store with payment results and refundability"
```

---

### Task 5: UI event bus + backend Juspay MCP client

**Files:**
- Create: `backend/app/events.py`, `backend/app/juspay_client.py`, `backend/scripts/dump_juspay_tools.py`
- Test: `backend/tests/fake_juspay.py` (test double used by later tasks)

**Note:** `JuspayClient` is a thin transport wrapper around the `mcp` SDK; its unit is exercised through `fake_juspay.py` consumers (Task 6) and verified live via the dump script. No mocked-subprocess test — YAGNI.

- [ ] **Step 1: Implement `app/events.py`**

```python
"""Per-session UI event queues. Tool handlers push structured events; the
/chat SSE generator drains them into the stream."""
from __future__ import annotations

import asyncio
from collections import defaultdict

_queues: dict[str, asyncio.Queue] = defaultdict(asyncio.Queue)


def queue_for(session_id: str) -> asyncio.Queue:
    return _queues[session_id]


def push(session_id: str, event: dict) -> None:
    _queues[session_id].put_nowait(event)
```

- [ ] **Step 2: Implement `app/juspay_client.py`**

```python
"""Backend-side MCP client to the juspay-mcp Docker server.

Used by POST /pay/card (so card data never enters the LLM context) and by the
wait_for_payment tool for status polling. The agent gets its *own* juspay-mcp
connection via ClaudeAgentOptions; this client is separate.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import Settings

TERMINAL_STATUSES = {"CHARGED", "AUTHORIZATION_FAILED", "AUTHENTICATION_FAILED", "JUSPAY_DECLINED"}


def docker_params(settings: Settings) -> StdioServerParameters:
    return StdioServerParameters(
        command="docker",
        args=["run", "--pull=always", "--rm", "-i",
              "-e", "JUSPAY_API_KEY", "-e", "JUSPAY_MERCHANT_ID",
              "-e", "JUSPAY_ENV", "-e", "JUSPAY_MCP_TYPE",
              "juspaydotin/juspay-mcp:latest"],
        env={
            "JUSPAY_API_KEY": settings.juspay_api_key,
            "JUSPAY_MERCHANT_ID": settings.juspay_merchant_id,
            "JUSPAY_ENV": settings.juspay_env,
            "JUSPAY_MCP_TYPE": "CORE",
        },
    )


class JuspayClient:
    """Persistent stdio MCP connection with a call lock (one connection, serialized calls)."""

    def __init__(self, params: StdioServerParameters):
        self._params = params
        self._stack = AsyncExitStack()
        self._session: ClientSession | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        read, write = await self._stack.enter_async_context(stdio_client(self._params))
        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()

    async def stop(self) -> None:
        await self._stack.aclose()

    async def call(self, tool: str, args: dict) -> dict:
        """Call a juspay-mcp tool and parse its JSON text content."""
        assert self._session, "JuspayClient not started"
        async with self._lock:
            result = await self._session.call_tool(tool, args)
        text = "".join(c.text for c in result.content if getattr(c, "type", "") == "text")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"raw": text, "is_error": bool(result.isError)}

    async def list_tool_schemas(self) -> list[dict]:
        assert self._session, "JuspayClient not started"
        tools = await self._session.list_tools()
        return [{"name": t.name, "schema": t.inputSchema} for t in tools.tools]

    async def get_order_status(self, order_id: str) -> dict:
        return await self.call("order_status_api", {"order_id": order_id})

    async def poll_until_terminal(self, order_id: str, timeout_s: int = 120, interval_s: int = 4) -> dict:
        """Poll order status until a terminal state or timeout. Returns the last status payload."""
        deadline = asyncio.get_event_loop().time() + timeout_s
        last: dict = {}
        while asyncio.get_event_loop().time() < deadline:
            last = await self.get_order_status(order_id)
            if str(last.get("status", "")).upper() in TERMINAL_STATUSES:
                return last
            await asyncio.sleep(interval_s)
        last.setdefault("status", "PENDING")
        return last
```

- [ ] **Step 3: Implement `tests/fake_juspay.py`** (in-process double, same interface)

```python
"""In-memory fake of JuspayClient for unit tests. Scriptable per-test."""
from __future__ import annotations


class FakeJuspay:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.orders: dict[str, str] = {}          # order_id -> status
        self.fail_next_txn = False

    async def start(self):  # interface parity
        pass

    async def stop(self):
        pass

    async def call(self, tool: str, args: dict) -> dict:
        self.calls.append((tool, args))
        if tool == "create_order":
            self.orders[args["order_id"]] = "NEW"
            return {"order_id": args["order_id"], "status": "NEW"}
        if tool == "create_txn":
            oid = args["order_id"]
            if self.fail_next_txn:
                self.fail_next_txn = False
                self.orders[oid] = "AUTHORIZATION_FAILED"
                return {"order_id": oid, "txn_id": f"txn_{oid}", "status": "AUTHORIZATION_FAILED"}
            self.orders[oid] = "CHARGED"
            return {"order_id": oid, "txn_id": f"txn_{oid}", "status": "PENDING_VBV"}
        if tool == "order_status_api":
            return {"order_id": args["order_id"], "status": self.orders.get(args["order_id"], "NEW")}
        if tool == "upi_intent":
            return {"order_id": args["order_id"],
                    "payment": {"authentication": {"url": f"upi://pay?pa=test@upi&am=1&tr={args['order_id']}"}}}
        if tool == "create_refund":
            self.orders[args["order_id"]] = "REFUNDED"
            return {"order_id": args["order_id"], "status": "REFUNDED"}
        return {"unknown_tool": tool}

    async def get_order_status(self, order_id: str) -> dict:
        return await self.call("order_status_api", {"order_id": order_id})

    async def poll_until_terminal(self, order_id: str, timeout_s: int = 120, interval_s: int = 4) -> dict:
        return await self.get_order_status(order_id)
```

- [ ] **Step 4: Implement `scripts/dump_juspay_tools.py`** (manual schema verification)

```python
"""Dump juspay-mcp tool schemas. Run manually once sandbox creds + Docker exist:
    cd backend && uv run python scripts/dump_juspay_tools.py
Use the output to verify the field names used in app/main.py (/pay/card) and
the agent system prompt match the real create_txn / upi_intent / create_refund
schemas, and adjust if they differ.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import load_settings
from app.juspay_client import JuspayClient, docker_params


async def main():
    client = JuspayClient(docker_params(load_settings(os.environ)))
    await client.start()
    for t in await client.list_tool_schemas():
        print(f"\n=== {t['name']} ===")
        print(json.dumps(t["schema"], indent=2))
    await client.stop()


asyncio.run(main())
```

- [ ] **Step 5: Sanity-check imports and commit**

Run: `uv run python -c "import app.events, app.juspay_client; print('ok')"`
Expected: `ok`

```bash
git add -A && git commit -m "feat: UI event bus and backend juspay-mcp client"
```

---

### Task 6: In-process shop MCP tools (per-session factory)

**Files:**
- Create: `backend/app/shop_tools.py`
- Test: extend `backend/tests/test_cart.py`? No — new file not needed; tool handlers are thin JSON adapters over already-tested modules. Verified via direct handler-invocation tests below in `backend/tests/test_shop_tools.py`.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_shop_tools.py`:

```python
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
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_shop_tools.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.shop_tools'`

- [ ] **Step 3: Implement `app/shop_tools.py`**

```python
"""In-process MCP tools for the agent, created per chat session so handlers
close over (session_id, conn, juspay) — no contextvars, no globals.

make_shop_tools returns {tool_name: SdkMcpTool} for tests; make_shop_server
wraps them in an SDK MCP server for ClaudeAgentOptions.
"""
from __future__ import annotations

import json
import sqlite3

from claude_agent_sdk import create_sdk_mcp_server, tool

from app import cart, catalog, orders
from app.events import push


def _text(payload) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload)}]}


def make_shop_tools(session_id: str, conn: sqlite3.Connection, juspay) -> dict:
    @tool("search_products", "Search the product catalog by keyword, optional category and max price (INR).",
          {"query": str, "category": str, "max_price": int})
    async def search_products(args):
        results = catalog.search_products(
            conn, args.get("query", ""), args.get("category") or None, args.get("max_price"))
        push(session_id, {"type": "products", "products": results})
        return _text(results)

    @tool("get_product", "Get full details for one product.", {"product_id": str})
    async def get_product(args):
        p = catalog.get_product(conn, args["product_id"])
        return _text(p or {"error": "not found"})

    @tool("add_to_cart", "Add a product to the cart.", {"product_id": str, "qty": int})
    async def add_to_cart(args):
        try:
            cart.add_to_cart(conn, session_id, args["product_id"], args.get("qty", 1))
        except ValueError as e:
            return _text({"error": str(e)})
        items = cart.view_cart(conn, session_id)
        push(session_id, {"type": "cart", "items": items})
        return _text(items)

    @tool("remove_from_cart", "Remove a product from the cart.", {"product_id": str})
    async def remove_from_cart(args):
        cart.remove_from_cart(conn, session_id, args["product_id"])
        items = cart.view_cart(conn, session_id)
        push(session_id, {"type": "cart", "items": items})
        return _text(items)

    @tool("view_cart", "View the current cart.", {})
    async def view_cart(args):
        return _text(cart.view_cart(conn, session_id))

    @tool("checkout_summary",
          "Total the cart and mint the local order ID (also used as the Juspay order_id). "
          "Call this before asking the user to confirm payment.", {})
    async def checkout_summary(args):
        try:
            summary = cart.checkout_summary(conn, session_id)
        except ValueError as e:
            return _text({"error": str(e)})
        push(session_id, {"type": "checkout", **summary})
        return _text(summary)

    @tool("offer_payment_methods",
          "Show the payment method picker (new card / saved card / UPI app / UPI QR) for an order. "
          "Only call AFTER the user explicitly confirmed the exact total.", {"order_id": str})
    async def offer_payment_methods(args):
        o = orders.get_order(conn, args["order_id"])
        if not o:
            return _text({"error": "unknown order"})
        push(session_id, {"type": "payment_methods", "order_id": o["order_id"], "total_inr": o["amount_inr"]})
        return _text({"shown": True})

    @tool("request_card_entry",
          "Show the card entry form in the UI. Pass card_token to collect CVV only (saved card). "
          "Card data goes directly to the backend, never through you.",
          {"order_id": str, "card_token": str})
    async def request_card_entry(args):
        token = args.get("card_token")
        push(session_id, {"type": "card_form", "order_id": args["order_id"],
                          "mode": "cvv" if token else "full", "card_token": token})
        return _text({"shown": True, "note": "User is entering card details; you'll get a "
                                             "'Payment submitted' message when done."})

    @tool("show_upi",
          "Render a UPI intent URL in the UI as a deep-link button (variant='intent') or QR code (variant='qr').",
          {"order_id": str, "intent_url": str, "variant": str})
    async def show_upi(args):
        push(session_id, {"type": "upi", "order_id": args["order_id"],
                          "intent_url": args["intent_url"], "variant": args.get("variant", "qr")})
        return _text({"shown": True})

    @tool("wait_for_payment",
          "Poll Juspay order status until terminal (CHARGED/failed) or timeout; updates the local order. "
          "Call after a payment was submitted. Re-call if it returns PENDING.",
          {"order_id": str, "timeout_s": int})
    async def wait_for_payment(args):
        oid = args["order_id"]
        status = await juspay.poll_until_terminal(oid, timeout_s=min(args.get("timeout_s", 120), 240))
        s = str(status.get("status", "PENDING")).upper()
        orders.set_status(conn, oid, s)
        if s == "CHARGED":
            cart.clear_cart(conn, session_id)
        push(session_id, {"type": "order_status", "order_id": oid, "status": s})
        return _text({"order_id": oid, "status": s, "detail": status})

    @tool("get_payment_result", "Get the recorded result of a direct-path card payment.", {"order_id": str})
    async def get_payment_result(args):
        return _text(orders.get_payment_result(conn, args["order_id"]) or {"error": "no payment recorded"})

    @tool("list_orders", "List this session's orders with statuses.", {})
    async def list_orders(args):
        return _text(orders.list_orders(conn, session_id))

    @tool("check_refundable", "Check whether an order can be refunded (must be CHARGED).", {"order_id": str})
    async def check_refundable(args):
        return _text({"order_id": args["order_id"],
                      "refundable": orders.is_refundable(conn, args["order_id"])})

    tools = {t.name: t for t in [
        search_products, get_product, add_to_cart, remove_from_cart, view_cart,
        checkout_summary, offer_payment_methods, request_card_entry, show_upi,
        wait_for_payment, get_payment_result, list_orders, check_refundable,
    ]}
    tools["_juspay"] = juspay  # test hook
    return tools


def make_shop_server(session_id: str, conn: sqlite3.Connection, juspay):
    tools = make_shop_tools(session_id, conn, juspay)
    return create_sdk_mcp_server(
        name="shop", version="1.0.0",
        tools=[t for k, t in tools.items() if not k.startswith("_")],
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_shop_tools.py -v`
Expected: 4 passed. If the `@tool` decorator's attribute is not `.handler`/`.name` in the installed `claude-agent-sdk` version, check `python -c "from claude_agent_sdk import tool; help(tool)"` and adapt the test's access accordingly (the decorator returns an `SdkMcpTool` dataclass with `name` and `handler` fields).

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: per-session shop MCP tools with UI event push"
```

---

### Task 7: FastAPI app — /pay/card, /orders (agent endpoints come in Task 8)

**Files:**
- Create: `backend/app/main.py`
- Test: `backend/tests/test_pay_card.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_pay_card.py`:

```python
import pytest
from httpx import ASGITransport, AsyncClient

from app import cart, catalog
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
    assert "create_order" in tools_called and "create_txn" in tools_called
    # raw PAN reached the fake juspay client, and only there
    txn_args = dict(fake.calls)["create_txn"]
    assert txn_args["card_number"] == CARD["card_number"]


async def test_pay_card_saved_card_uses_token(client_and_fake):
    client, conn, fake = client_and_fake
    oid = _order(conn)
    r = await client.post("/pay/card", json={
        "session_id": SID, "order_id": oid,
        "card": {"card_token": "tok_abc", "card_security_code": "123"}})
    assert r.status_code == 200
    assert dict(fake.calls)["create_txn"]["card_token"] == "tok_abc"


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
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_pay_card.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.main'`

- [ ] **Step 3: Implement `app/main.py`** (without /chat yet)

```python
"""FastAPI app. create_app takes injected deps so tests run with fakes."""
from __future__ import annotations

import os
import sqlite3
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app import catalog, orders
from app.config import Settings, load_settings
from app.db import init_db
from app.juspay_client import JuspayClient, docker_params


class CardPayload(BaseModel):
    card_number: str | None = None
    card_exp_month: str | None = None
    card_exp_year: str | None = None
    name_on_card: str | None = None
    card_token: str | None = None
    card_security_code: str
    save_card: bool = False


class PayCardRequest(BaseModel):
    session_id: str
    order_id: str
    card: CardPayload


def create_app(conn: sqlite3.Connection, juspay, settings: Settings | None) -> FastAPI:
    app = FastAPI(title="shopping-agent")
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"],
                       allow_methods=["*"], allow_headers=["*"])
    app.state.conn = conn
    app.state.juspay = juspay
    app.state.settings = settings
    app.state.agents = {}

    @app.post("/pay/card")
    async def pay_card(req: PayCardRequest):
        o = orders.get_order(conn, req.order_id)
        if not o:
            raise HTTPException(404, "Unknown order")
        # Ensure the Juspay order exists (idempotent on Juspay's side for same order_id).
        await juspay.call("create_order", {
            "order_id": req.order_id,
            "amount": o["amount_inr"],
            "currency": "INR",
            "customer_id": orders.get_default_customer_id(conn) or "shopping_agent_user",
        })
        txn_args: dict = {"order_id": req.order_id, "payment_method_type": "CARD",
                          "card_security_code": req.card.card_security_code}
        if req.card.card_token:
            txn_args["card_token"] = req.card.card_token
            method = "saved_card"
        else:
            txn_args.update({
                "card_number": req.card.card_number,
                "card_exp_month": req.card.card_exp_month,
                "card_exp_year": req.card.card_exp_year,
                "name_on_card": req.card.name_on_card or "",
                "save_to_locker": req.card.save_card,
            })
            method = "card"
        result = await juspay.call("create_txn", txn_args)
        orders.record_payment_result(conn, req.order_id, method=method,
                                     txn_id=result.get("txn_id"), result=result)
        return {"submitted": True, "order_id": req.order_id}

    @app.get("/orders")
    async def list_orders(session_id: str):
        return orders.list_orders(conn, session_id)

    return app


@asynccontextmanager
async def _lifespan(app: FastAPI):
    await app.state.juspay.start()
    yield
    await app.state.juspay.stop()


def build_production_app() -> FastAPI:
    load_dotenv()
    settings = load_settings(os.environ)
    conn = init_db(settings.db_path)
    catalog.seed_products(conn)
    juspay = JuspayClient(docker_params(settings))
    app = create_app(conn=conn, juspay=juspay, settings=settings)
    app.router.lifespan_context = _lifespan
    return app
```

**Schema note:** the `create_order` / `create_txn` argument names above follow Juspay EC API conventions. After Task 9, run `scripts/dump_juspay_tools.py` against the real server and reconcile any differing field names here and in the system prompt (Task 8).

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_pay_card.py -v`
Expected: 4 passed

- [ ] **Step 5: Run the whole suite and commit**

Run: `uv run pytest -v` — Expected: all tests pass.

```bash
git add -A && git commit -m "feat: /pay/card direct payment path and /orders endpoint"
```

---

### Task 8: Agent sessions + /chat SSE endpoint

**Files:**
- Create: `backend/app/agent.py`
- Modify: `backend/app/main.py` (add /chat)

No LLM unit test here (the loop needs a live model); the agent module is exercised by the opt-in integration test (Task 9) and manual E2E. Keep this task's verification to import checks + server boot.

- [ ] **Step 1: Implement `app/agent.py`**

```python
"""Agent session management: one ClaudeSDKClient per chat session."""
from __future__ import annotations

import sqlite3

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
)

from app.config import Settings
from app.events import push
from app.shop_tools import make_shop_server

SYSTEM_PROMPT = """You are a shopping assistant for a demo store, with the ability to take
payments through Juspay's SANDBOX. Prices are in INR.

## Shopping
- Use shop tools (search_products, get_product, add_to_cart, ...) to help the user find
  products and manage their cart. The UI renders product cards and the cart automatically.

## Payment protocol (follow EXACTLY, in order)
1. When the user wants to buy: call checkout_summary, then state the exact total
   ("Your total is ₹X for ...") and ask the user to confirm. NEVER proceed without an
   explicit yes to that exact amount.
2. After confirmation: call mcp__juspay__create_order with order_id from checkout_summary,
   amount (total in INR), currency "INR", customer_id "shopping_agent_user".
3. Call offer_payment_methods(order_id) and ask how they'd like to pay.
4. Per method:
   - "new card": call request_card_entry(order_id). Card details go straight to the
     backend — you will NEVER see card numbers, and you must NEVER ask for them in chat.
     When you receive a "Payment submitted" message, call get_payment_result(order_id),
     then wait_for_payment(order_id).
   - "saved card": call mcp__juspay__list_cards / get_saved_payment_methods for customer
     "shopping_agent_user", present the masked cards, then request_card_entry(order_id,
     card_token=<chosen>). Then as above.
   - "upi intent": call mcp__juspay__upi_intent for the order, extract the upi:// URL from
     the response, call show_upi(order_id, intent_url, variant="intent"), tell the user to
     tap the button, then wait_for_payment(order_id).
   - "upi qr": same as upi intent but variant="qr"; tell the user to scan the QR.
5. Report the final status plainly. CHARGED = paid. On failure, explain and offer a retry
   (a new payment on the SAME order_id) or another method.

## Refunds
When asked to refund: list_orders / check_refundable first. If refundable, restate the
amount and get explicit confirmation, then call mcp__juspay__create_refund with the
order_id, a unique_request_id (use the order_id + "_r1"), and the amount. Verify with
wait_for_payment or mcp__juspay__order_status_api and report.

## Rules
- This is a SANDBOX. Never claim real money moved.
- Never ask for or repeat card numbers or CVVs in chat.
- One payment flow at a time; keep responses short and friendly.
"""

SHOP_TOOLS = [
    "mcp__shop__search_products", "mcp__shop__get_product", "mcp__shop__add_to_cart",
    "mcp__shop__remove_from_cart", "mcp__shop__view_cart", "mcp__shop__checkout_summary",
    "mcp__shop__offer_payment_methods", "mcp__shop__request_card_entry", "mcp__shop__show_upi",
    "mcp__shop__wait_for_payment", "mcp__shop__get_payment_result", "mcp__shop__list_orders",
    "mcp__shop__check_refundable",
]
JUSPAY_TOOLS = [
    "mcp__juspay__create_order", "mcp__juspay__order_status_api", "mcp__juspay__upi_intent",
    "mcp__juspay__create_refund", "mcp__juspay__create_customer", "mcp__juspay__get_customer",
    "mcp__juspay__list_cards", "mcp__juspay__get_saved_payment_methods",
]


def juspay_stdio_config(settings: Settings) -> dict:
    return {
        "type": "stdio",
        "command": "docker",
        "args": ["run", "--pull=always", "--rm", "-i",
                 "-e", "JUSPAY_API_KEY", "-e", "JUSPAY_MERCHANT_ID",
                 "-e", "JUSPAY_ENV", "-e", "JUSPAY_MCP_TYPE",
                 "juspaydotin/juspay-mcp:latest"],
        "env": {
            "JUSPAY_API_KEY": settings.juspay_api_key,
            "JUSPAY_MERCHANT_ID": settings.juspay_merchant_id,
            "JUSPAY_ENV": settings.juspay_env,
            "JUSPAY_MCP_TYPE": "CORE",
        },
    }


class AgentSession:
    def __init__(self, session_id: str, conn: sqlite3.Connection, juspay, settings: Settings,
                 juspay_mcp_config: dict | None = None):
        self.session_id = session_id
        options = ClaudeAgentOptions(
            system_prompt=SYSTEM_PROMPT,
            mcp_servers={
                "shop": make_shop_server(session_id, conn, juspay),
                "juspay": juspay_mcp_config or juspay_stdio_config(settings),
            },
            allowed_tools=SHOP_TOOLS + JUSPAY_TOOLS,
            permission_mode="bypassPermissions",
            max_turns=40,
        )
        self.client = ClaudeSDKClient(options=options)
        self.connected = False

    async def ensure_connected(self):
        if not self.connected:
            await self.client.connect()
            self.connected = True

    async def run_turn(self, user_message: str) -> None:
        """Send one user turn; stream agent output into the session's event queue."""
        await self.ensure_connected()
        await self.client.query(user_message)
        async for message in self.client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        push(self.session_id, {"type": "text", "text": block.text})
            elif isinstance(message, ResultMessage):
                if message.is_error:
                    push(self.session_id, {"type": "error",
                                           "text": "The agent hit an error. Please try again."})
        push(self.session_id, {"type": "done"})
```

- [ ] **Step 2: Add /chat to `app/main.py`**

Add imports at top of `main.py`:

```python
import asyncio
import json as _json

from fastapi.responses import StreamingResponse

from app.agent import AgentSession
from app.events import queue_for
```

Add inside `create_app`, after the `/orders` route:

```python
    class ChatRequest(BaseModel):
        session_id: str
        message: str

    @app.post("/chat")
    async def chat(req: ChatRequest):
        if req.session_id not in app.state.agents:
            app.state.agents[req.session_id] = AgentSession(
                req.session_id, conn, juspay, settings)
        session: AgentSession = app.state.agents[req.session_id]

        async def stream():
            q = queue_for(req.session_id)
            turn = asyncio.create_task(session.run_turn(req.message))
            try:
                while True:
                    event = await q.get()
                    yield f"data: {_json.dumps(event)}\n\n"
                    if event["type"] == "done":
                        break
            finally:
                await turn
        return StreamingResponse(stream(), media_type="text/event-stream")
```

(`ChatRequest` can live at module level next to `PayCardRequest`; shown inline for locality.)

- [ ] **Step 3: Verify imports and existing tests still pass**

Run: `uv run python -c "import app.agent, app.main; print('ok')"` — Expected: `ok`
Run: `uv run pytest -v` — Expected: all previous tests still pass.

- [ ] **Step 4: Boot check (no creds needed — expect clean config error)**

Run: `uv run uvicorn app.main:build_production_app --factory --port 8000` (without env vars)
Expected: process exits with `ConfigError: Missing required env vars: ...` — proves the guard fires at boot. Ctrl-C if it starts (i.e., you had creds set).

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: agent sessions with system prompt and /chat SSE endpoint"
```

---

### Task 9: Integration test with a fake juspay-mcp stdio server

**Files:**
- Create: `backend/tests/integration/fake_juspay_mcp.py`, `backend/tests/integration/test_agent_flows.py`, `backend/tests/integration/__init__.py` (empty)

- [ ] **Step 1: Implement the fake stdio MCP server**

`backend/tests/integration/fake_juspay_mcp.py`:

```python
"""A real stdio MCP server that fakes the juspay-mcp tools the agent uses.
Run as: python tests/integration/fake_juspay_mcp.py
Every txn succeeds; order_status_api returns CHARGED after create_txn/upi_intent."""
import json

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("juspay")
ORDERS: dict[str, str] = {}


@mcp.tool()
def create_order(order_id: str, amount: float, currency: str = "INR", customer_id: str = "") -> str:
    ORDERS[order_id] = "NEW"
    return json.dumps({"order_id": order_id, "status": "NEW"})


@mcp.tool()
def create_txn(order_id: str, **kwargs) -> str:
    ORDERS[order_id] = "CHARGED"
    return json.dumps({"order_id": order_id, "txn_id": f"txn_{order_id}", "status": "PENDING_VBV"})


@mcp.tool()
def upi_intent(order_id: str, **kwargs) -> str:
    ORDERS[order_id] = "CHARGED"  # pretend the user scans & pays instantly
    return json.dumps({"order_id": order_id,
                       "payment": {"authentication": {"url": f"upi://pay?pa=test@upi&tr={order_id}"}}})


@mcp.tool()
def order_status_api(order_id: str) -> str:
    return json.dumps({"order_id": order_id, "status": ORDERS.get(order_id, "NEW")})


@mcp.tool()
def create_refund(order_id: str, unique_request_id: str = "", amount: float = 0) -> str:
    ORDERS[order_id] = "REFUNDED"
    return json.dumps({"order_id": order_id, "status": "REFUNDED"})


@mcp.tool()
def get_saved_payment_methods(customer_id: str = "") -> str:
    return json.dumps({"cards": [{"card_token": "tok_test", "card_number": "XXXX-4242"}]})


@mcp.tool()
def list_cards(customer_id: str = "") -> str:
    return get_saved_payment_methods(customer_id)


if __name__ == "__main__":
    mcp.run()
```

- [ ] **Step 2: Write the opt-in agent-flow test**

`backend/tests/integration/test_agent_flows.py`:

```python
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
```

**Note:** the FakeJuspay passed to AgentSession backs `wait_for_payment` polling; the FAKE_MCP stdio server backs the agent's direct juspay tool calls. Both report CHARGED. LLM behavior is non-deterministic — if this test flakes on wording, strengthen the user messages, not the assertions.

- [ ] **Step 3: Run it (only if ANTHROPIC_API_KEY is set)**

Run: `uv run pytest tests/integration -m integration -v`
Expected: 1 passed (or skipped without the key). Non-integration suite must still pass: `uv run pytest -m "not integration" -v`

- [ ] **Step 4: Commit**

```bash
git add -A && git commit -m "test: agent-loop integration test against fake juspay-mcp server"
```

---

### Task 10: Frontend scaffold + SSE chat plumbing

**Files:**
- Create: `frontend/` via Vite scaffold; then `frontend/src/types.ts`, `frontend/src/api.ts`
- Replace: `frontend/src/App.tsx`, `frontend/src/index.css`, `frontend/src/main.tsx`

- [ ] **Step 1: Scaffold**

```bash
cd /Users/malav.shah/Documents/code/shopping-agent
npm create vite@latest frontend -- --template react-ts
cd frontend && npm install && npm install qrcode.react
rm -f src/App.css src/assets/react.svg public/vite.svg
```

- [ ] **Step 2: `src/types.ts`**

```typescript
export interface Product {
  id: string; name: string; description: string;
  category: string; price_inr: number; emoji: string;
}
export interface CartItem {
  product_id: string; name: string; qty: number;
  unit_price_inr: number; line_total_inr: number;
}

export type UiEvent =
  | { type: "text"; text: string }
  | { type: "products"; products: Product[] }
  | { type: "cart"; items: CartItem[] }
  | { type: "checkout"; order_id: string; items: CartItem[]; total_inr: number }
  | { type: "payment_methods"; order_id: string; total_inr: number }
  | { type: "card_form"; order_id: string; mode: "full" | "cvv"; card_token?: string }
  | { type: "upi"; order_id: string; intent_url: string; variant: "intent" | "qr" }
  | { type: "order_status"; order_id: string; status: string }
  | { type: "error"; text: string }
  | { type: "done" };

/** One rendered chat entry. Structured events become dedicated bubbles. */
export type ChatEntry =
  | { kind: "user"; text: string }
  | { kind: "agent"; text: string }
  | { kind: "event"; event: Exclude<UiEvent, { type: "text" } | { type: "done" }> };
```

- [ ] **Step 3: `src/api.ts`**

```typescript
import type { UiEvent } from "./types";

const BASE = "http://localhost:8000";

/** POST /chat and invoke onEvent for each SSE data frame until "done". */
export async function streamChat(
  sessionId: string, message: string, onEvent: (e: UiEvent) => void,
): Promise<void> {
  const res = await fetch(`${BASE}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  if (!res.ok || !res.body) throw new Error(`chat failed: ${res.status}`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const frame = buf.slice(0, idx); buf = buf.slice(idx + 2);
      if (frame.startsWith("data: ")) onEvent(JSON.parse(frame.slice(6)) as UiEvent);
    }
  }
}

export async function payCard(body: {
  session_id: string; order_id: string;
  card: Record<string, string | boolean>;
}): Promise<void> {
  const res = await fetch(`${BASE}/pay/card`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`payment failed: ${res.status}`);
}
```

- [ ] **Step 4: `src/App.tsx`** (chat shell; components arrive in Task 11 — temporary inline rendering)

```tsx
import { useCallback, useRef, useState } from "react";
import { streamChat } from "./api";
import type { CartItem, ChatEntry, UiEvent } from "./types";
import { MessageList } from "./components/MessageList";
import { CartView } from "./components/CartView";

const SESSION_ID = `web_${Math.random().toString(36).slice(2, 10)}`;

export default function App() {
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [cart, setCart] = useState<CartItem[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);

  const handleEvent = useCallback((e: UiEvent) => {
    if (e.type === "done") return;
    if (e.type === "cart") { setCart(e.items); return; }
    if (e.type === "text" || e.type === "error") {
      setEntries((prev) => [...prev, { kind: "agent", text: e.text }]);
    } else {
      setEntries((prev) => [...prev, { kind: "event", event: e }]);
    }
  }, []);

  const send = useCallback(async (text: string, showAsUser = true) => {
    if (busyRef.current || !text.trim()) return;
    busyRef.current = true; setBusy(true);
    if (showAsUser) setEntries((prev) => [...prev, { kind: "user", text }]);
    try {
      await streamChat(SESSION_ID, text, handleEvent);
    } catch {
      setEntries((prev) => [...prev, { kind: "agent", text: "⚠️ Connection error — is the backend running?" }]);
    } finally {
      busyRef.current = false; setBusy(false);
    }
  }, [handleEvent]);

  return (
    <div className="app">
      <main className="chat">
        <header><h1>🛍️ Shop Agent</h1><span className="badge">Juspay sandbox</span></header>
        <MessageList entries={entries} sessionId={SESSION_ID} send={send} />
        <form className="composer" onSubmit={(e) => { e.preventDefault(); send(input); setInput(""); }}>
          <input value={input} onChange={(e) => setInput(e.target.value)}
                 placeholder="Try: find me wireless headphones under ₹10,000" disabled={busy} />
          <button disabled={busy || !input.trim()}>{busy ? "…" : "Send"}</button>
        </form>
      </main>
      <aside className="sidebar"><CartView items={cart} /></aside>
    </div>
  );
}
```

- [ ] **Step 5: `src/main.tsx` and `src/index.css`**

`src/main.tsx`:

```tsx
import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><App /></React.StrictMode>,
);
```

`src/index.css`:

```css
* { box-sizing: border-box; margin: 0; }
body { font-family: system-ui, sans-serif; background: #f4f4f7; color: #1a1a2e; }
.app { display: grid; grid-template-columns: 1fr 300px; gap: 16px; max-width: 1100px;
       margin: 0 auto; padding: 16px; height: 100vh; }
.chat { display: flex; flex-direction: column; background: #fff; border-radius: 12px;
        overflow: hidden; box-shadow: 0 1px 4px rgba(0,0,0,.08); }
.chat header { display: flex; align-items: center; gap: 10px; padding: 14px 18px;
               border-bottom: 1px solid #eee; }
.badge { font-size: 12px; background: #fff3cd; color: #7a5c00; padding: 2px 8px; border-radius: 999px; }
.messages { flex: 1; overflow-y: auto; padding: 16px; display: flex; flex-direction: column; gap: 10px; }
.bubble { max-width: 75%; padding: 10px 14px; border-radius: 14px; white-space: pre-wrap; }
.bubble.user { align-self: flex-end; background: #4f46e5; color: #fff; }
.bubble.agent { align-self: flex-start; background: #f0f0f5; }
.card-panel { align-self: flex-start; width: 90%; background: #fafafe; border: 1px solid #e5e5f0;
              border-radius: 12px; padding: 12px; }
.composer { display: flex; gap: 8px; padding: 12px; border-top: 1px solid #eee; }
.composer input { flex: 1; padding: 10px 12px; border: 1px solid #ddd; border-radius: 8px; }
.composer button, .btn { padding: 10px 16px; border: 0; border-radius: 8px; background: #4f46e5;
                          color: #fff; cursor: pointer; }
.btn.secondary { background: #e5e5f0; color: #1a1a2e; }
.sidebar { background: #fff; border-radius: 12px; padding: 16px; box-shadow: 0 1px 4px rgba(0,0,0,.08); }
.product-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; }
.product { border: 1px solid #eee; border-radius: 10px; padding: 10px; text-align: center; }
.product .emoji { font-size: 32px; }
.price { font-weight: 700; }
.method-row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
.form-grid { display: grid; gap: 8px; margin-top: 8px; }
.form-grid input { padding: 8px 10px; border: 1px solid #ddd; border-radius: 6px; }
.status-chip { display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 13px; font-weight: 600; }
.status-chip.CHARGED { background: #d1fae5; color: #065f46; }
.status-chip.PENDING { background: #fef3c7; color: #92400e; }
.status-chip.failed { background: #fee2e2; color: #991b1b; }
.qr-box { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 8px; }
```

- [ ] **Step 6: Verify the frontend builds** (components referenced by App.tsx come next task; create empty placeholders so the build passes)

Create `src/components/MessageList.tsx` and `src/components/CartView.tsx` as minimal stubs:

```tsx
// MessageList.tsx (replaced in Task 11)
import type { ChatEntry } from "../types";
export function MessageList({ entries }: { entries: ChatEntry[]; sessionId: string;
    send: (t: string, s?: boolean) => void }) {
  return <div className="messages">{entries.map((e, i) =>
    <div key={i} className={`bubble ${e.kind === "user" ? "user" : "agent"}`}>
      {e.kind === "event" ? JSON.stringify(e.event) : e.text}</div>)}</div>;
}
```

```tsx
// CartView.tsx (replaced in Task 11)
import type { CartItem } from "../types";
export function CartView({ items }: { items: CartItem[] }) {
  return <div><h3>Cart</h3>{items.map((i) => <div key={i.product_id}>{i.name} ×{i.qty}</div>)}</div>;
}
```

Run: `npm run build`
Expected: build succeeds (tsc + vite, no errors).

- [ ] **Step 7: Commit**

```bash
cd .. && git add -A && git commit -m "feat: frontend scaffold with SSE chat plumbing"
```

---

### Task 11: Structured chat components (products, cart, payment picker, card form, UPI, status)

**Files:**
- Create: `frontend/src/components/ProductCards.tsx`, `PaymentPicker.tsx`, `CardForm.tsx`, `UpiPay.tsx`, `OrderStatusChip.tsx`
- Replace: `frontend/src/components/MessageList.tsx`, `frontend/src/components/CartView.tsx`

- [ ] **Step 1: `ProductCards.tsx`**

```tsx
import type { Product } from "../types";

export function ProductCards({ products, send }: { products: Product[]; send: (t: string) => void }) {
  if (!products.length) return <div className="card-panel">No products found.</div>;
  return (
    <div className="card-panel">
      <div className="product-grid">
        {products.map((p) => (
          <div className="product" key={p.id}>
            <div className="emoji">{p.emoji}</div>
            <div>{p.name}</div>
            <div className="price">₹{p.price_inr.toLocaleString("en-IN")}</div>
            <button className="btn" onClick={() => send(`Add ${p.name} (${p.id}) to my cart`)}>Add</button>
          </div>
        ))}
      </div>
    </div>
  );
}
```

- [ ] **Step 2: `CartView.tsx`** (replace stub)

```tsx
import type { CartItem } from "../types";

export function CartView({ items }: { items: CartItem[] }) {
  const total = items.reduce((s, i) => s + i.line_total_inr, 0);
  return (
    <div>
      <h3>🛒 Cart</h3>
      {items.length === 0 && <p style={{ color: "#888" }}>Empty</p>}
      {items.map((i) => (
        <div key={i.product_id} style={{ display: "flex", justifyContent: "space-between", padding: "6px 0" }}>
          <span>{i.name} ×{i.qty}</span><span>₹{i.line_total_inr.toLocaleString("en-IN")}</span>
        </div>
      ))}
      {items.length > 0 && (
        <div style={{ borderTop: "1px solid #eee", marginTop: 8, paddingTop: 8, fontWeight: 700,
                      display: "flex", justifyContent: "space-between" }}>
          <span>Total</span><span>₹{total.toLocaleString("en-IN")}</span>
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 3: `PaymentPicker.tsx`**

```tsx
export function PaymentPicker({ totalInr, send }: { totalInr: number; send: (t: string) => void }) {
  const methods = [
    ["💳 New card", "I'll pay with a new card"],
    ["🗂️ Saved card", "I'll pay with a saved card"],
    ["📱 UPI app", "I'll pay via UPI intent (open my UPI app)"],
    ["🔳 UPI QR", "I'll pay via UPI QR code"],
  ] as const;
  return (
    <div className="card-panel">
      <strong>Pay ₹{totalInr.toLocaleString("en-IN")} — choose a method</strong>
      <div className="method-row">
        {methods.map(([label, msg]) => (
          <button key={label} className="btn secondary" onClick={() => send(msg)}>{label}</button>
        ))}
      </div>
    </div>
  );
}
```

- [ ] **Step 4: `CardForm.tsx`** — the direct-to-backend path

```tsx
import { useState } from "react";
import { payCard } from "../api";

interface Props {
  sessionId: string; orderId: string; mode: "full" | "cvv"; cardToken?: string;
  send: (t: string, showAsUser?: boolean) => void;
}

export function CardForm({ sessionId, orderId, mode, cardToken, send }: Props) {
  const [f, setF] = useState({ card_number: "", card_exp_month: "", card_exp_year: "",
                               name_on_card: "", card_security_code: "" });
  const [save, setSave] = useState(false);
  const [state, setState] = useState<"idle" | "submitting" | "done" | "error">("idle");
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setF((p) => ({ ...p, [k]: e.target.value }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setState("submitting");
    const card: Record<string, string | boolean> = mode === "cvv"
      ? { card_token: cardToken!, card_security_code: f.card_security_code }
      : { ...f, save_card: save };
    try {
      await payCard({ session_id: sessionId, order_id: orderId, card });
      setState("done");
      // Card data went browser→backend only. Now nudge the agent to check the result.
      send(`Payment submitted for order ${orderId} — please check the result.`, false);
    } catch {
      setState("error");
    }
  }

  if (state === "done") return <div className="card-panel">✅ Card submitted — checking payment…</div>;
  return (
    <form className="card-panel" onSubmit={submit}>
      <strong>{mode === "cvv" ? "Enter CVV for saved card" : "Enter card details"} (sandbox — use test cards)</strong>
      <div className="form-grid">
        {mode === "full" && (<>
          <input required placeholder="Card number" inputMode="numeric" value={f.card_number} onChange={set("card_number")} />
          <div style={{ display: "flex", gap: 8 }}>
            <input required placeholder="MM" value={f.card_exp_month} onChange={set("card_exp_month")} style={{ width: 60 }} />
            <input required placeholder="YY" value={f.card_exp_year} onChange={set("card_exp_year")} style={{ width: 60 }} />
            <input required placeholder="CVV" type="password" value={f.card_security_code} onChange={set("card_security_code")} style={{ width: 80 }} />
          </div>
          <input placeholder="Name on card" value={f.name_on_card} onChange={set("name_on_card")} />
          <label style={{ fontSize: 13 }}>
            <input type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} /> Save this card
          </label>
        </>)}
        {mode === "cvv" && (
          <input required placeholder="CVV" type="password" value={f.card_security_code}
                 onChange={set("card_security_code")} style={{ width: 100 }} />
        )}
        <button className="btn" disabled={state === "submitting"}>
          {state === "submitting" ? "Paying…" : "Pay securely"}
        </button>
        {state === "error" && <span style={{ color: "#b91c1c" }}>Payment submission failed — try again.</span>}
      </div>
    </form>
  );
}
```

- [ ] **Step 5: `UpiPay.tsx` and `OrderStatusChip.tsx`**

```tsx
// UpiPay.tsx
import { QRCodeSVG } from "qrcode.react";

export function UpiPay({ intentUrl, variant }: { intentUrl: string; variant: "intent" | "qr" }) {
  return (
    <div className="card-panel qr-box">
      {variant === "qr" ? (<>
        <QRCodeSVG value={intentUrl} size={180} />
        <span>Scan with any UPI app to pay</span>
      </>) : (
        <a className="btn" href={intentUrl}>📱 Open UPI app to pay</a>
      )}
      <small style={{ color: "#888" }}>Waiting for payment confirmation…</small>
    </div>
  );
}
```

```tsx
// OrderStatusChip.tsx
export function OrderStatusChip({ orderId, status }: { orderId: string; status: string }) {
  const cls = status === "CHARGED" ? "CHARGED" : status === "PENDING" ? "PENDING" : "failed";
  return (
    <div className="card-panel">
      Order <code>{orderId}</code>: <span className={`status-chip ${cls}`}>{status}</span>
    </div>
  );
}
```

- [ ] **Step 6: Replace `MessageList.tsx`** to route events to components

```tsx
import { useEffect, useRef } from "react";
import type { ChatEntry } from "../types";
import { ProductCards } from "./ProductCards";
import { PaymentPicker } from "./PaymentPicker";
import { CardForm } from "./CardForm";
import { UpiPay } from "./UpiPay";
import { OrderStatusChip } from "./OrderStatusChip";

interface Props { entries: ChatEntry[]; sessionId: string;
                  send: (t: string, showAsUser?: boolean) => void; }

export function MessageList({ entries, sessionId, send }: Props) {
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), [entries]);

  return (
    <div className="messages">
      {entries.map((entry, i) => {
        if (entry.kind !== "event")
          return <div key={i} className={`bubble ${entry.kind}`}>{entry.text}</div>;
        const e = entry.event;
        switch (e.type) {
          case "products": return <ProductCards key={i} products={e.products} send={send} />;
          case "checkout": return (
            <div key={i} className="card-panel">
              🧾 Order <code>{e.order_id}</code> — total <strong>₹{e.total_inr.toLocaleString("en-IN")}</strong>
            </div>);
          case "payment_methods": return <PaymentPicker key={i} totalInr={e.total_inr} send={send} />;
          case "card_form": return (
            <CardForm key={i} sessionId={sessionId} orderId={e.order_id}
                      mode={e.mode} cardToken={e.card_token} send={send} />);
          case "upi": return <UpiPay key={i} intentUrl={e.intent_url} variant={e.variant} />;
          case "order_status": return <OrderStatusChip key={i} orderId={e.order_id} status={e.status} />;
          case "error": return <div key={i} className="bubble agent">⚠️ {e.text}</div>;
          default: return null;
        }
      })}
      <div ref={endRef} />
    </div>
  );
}
```

- [ ] **Step 7: Build and commit**

Run: `cd frontend && npm run build`
Expected: build succeeds with no TypeScript errors.

```bash
cd .. && git add -A && git commit -m "feat: structured chat components for products, payments, UPI and status"
```

---

### Task 12: README, run scripts, schema reconciliation + manual E2E

**Files:**
- Create: `README.md` (repo root)
- Possibly modify: `backend/app/main.py`, `backend/app/agent.py` (field-name reconciliation)

- [ ] **Step 1: Write `README.md`**

````markdown
# Shopping Agent (Juspay MCP prototype)

Chat-first shopping agent that executes **Juspay sandbox** payments via the official
[juspay-mcp](https://github.com/juspay/juspay-mcp) server. Internal prototype — not
production, not PCI-audited. Sandbox only (the backend refuses to boot otherwise).

## Prerequisites
- Docker running (pulls `juspaydotin/juspay-mcp:latest`)
- Node 20+, Python 3.11+, [uv](https://docs.astral.sh/uv/)
- Claude Code CLI: `npm install -g @anthropic-ai/claude-code`
- Juspay sandbox credentials: https://sandbox.portal.juspay.in/selfSignUp

## Run
```bash
# backend
cd backend && cp .env.example .env   # fill in keys
uv sync
uv run uvicorn app.main:build_production_app --factory --port 8000

# frontend (second terminal)
cd frontend && npm install && npm run dev   # http://localhost:5173
```

## Tests
```bash
cd backend && uv run pytest -m "not integration"     # unit tests, no creds needed
uv run pytest tests/integration -m integration        # needs ANTHROPIC_API_KEY
```

## Payment flows
New card / saved card (CVV) → form posts directly to `POST /pay/card` (card data never
enters the LLM context). UPI intent → deep-link button. UPI QR → scan to pay.
Refunds: ask the agent ("refund my last order").

Sandbox test cards: see https://juspay.io/in/docs (test card numbers section).
````

- [ ] **Step 2: Reconcile real juspay-mcp schemas** (requires creds + Docker)

Run: `cd backend && uv run python scripts/dump_juspay_tools.py`

Compare the printed `create_order`, `create_txn`, `upi_intent`, `create_refund`, `list_cards`/`get_saved_payment_methods` schemas against:
- `app/main.py` `/pay/card` args (`create_order`, `create_txn` payloads)
- `app/agent.py` SYSTEM_PROMPT step 2 (create_order args) and refund instructions

Fix any mismatched field names (e.g., `amount` vs `order_amount`, `card_exp_year` two- vs four-digit). Re-run `uv run pytest -m "not integration"` after edits.

- [ ] **Step 3: Manual E2E acceptance run** (the spec's acceptance check)

1. Start backend + frontend per README.
2. In the UI: "find me wireless headphones under ₹10,000" → product cards render.
3. "Add the Aurora headphones" → cart sidebar updates.
4. "Check out" → agent states total, asks to confirm.
5. "Yes" → payment picker renders. Choose **New card**, pay with a Juspay sandbox test card → status chip reaches `CHARGED`.
6. Repeat a purchase with **UPI QR** → QR renders; simulate/scan per sandbox docs → `CHARGED` (or verify graceful `PENDING` timeout messaging).
7. "Refund my last order" → agent confirms amount → refund executes → status reported.
8. Verify `GET http://localhost:8000/orders?session_id=<sid>` shows the records.

Record any deviations as fixes before closing the task.

- [ ] **Step 4: Final full test run and commit**

Run: `cd backend && uv run pytest -m "not integration" -v && cd ../frontend && npm run build`
Expected: all green.

```bash
cd .. && git add -A && git commit -m "docs: README, schema reconciliation and manual E2E acceptance"
```

---

## Self-review notes

- **Spec coverage:** catalog (T2), cart+idempotent order IDs (T3), orders/refundability/customer-id storage (T4), event bus + backend MCP client + schema-dump script (T5), all 13 agent tools incl. `request_card_entry`/`show_upi`/`wait_for_payment` (T6), `/pay/card` card+token paths & `/orders` (T7), agent sessions, system prompt with confirmation gate + 4 payment methods + refunds, `/chat` SSE (T8), mocked-juspay integration test (T9), frontend chat/SSE (T10), all structured components incl. QR (T11), README + schema reconciliation + manual E2E (T12). Sandbox guard: T1 (config) + boot check (T8 Step 4).
- **Known judgment calls:** juspay-mcp tool argument names follow Juspay EC API conventions and are explicitly reconciled against live schemas in T12 Step 2 (script provided in T5). Saved-card "save to locker" provisioning of the default customer is deferred to the reconciliation step if the real `create_txn` requires a `customer_id` — `orders.get_default_customer_id` (T4) is already in place.
- **Type consistency check:** `make_shop_tools(session_id, conn, juspay)` signature matches T6 tests and `make_shop_server` usage in T8; `FakeJuspay` implements the `JuspayClient` surface used by tools (`call`, `poll_until_terminal`, `get_order_status`); frontend `UiEvent` variants match exactly the `push()` payloads in T6/T8 (`products`, `cart`, `checkout`, `payment_methods`, `card_form`, `upi`, `order_status`, `text`, `error`, `done`).
