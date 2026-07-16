# Shopping Agent with Juspay MCP Payments — Design

**Date:** 2026-07-16
**Status:** Approved
**Purpose:** Internal prototype to validate an agent-driven shopping + payment flow using the official Juspay MCP server, against the Juspay sandbox.

## Overview

A chat-first shopping agent. The user converses with the agent, which searches a seeded mock catalog, builds a cart, and — after explicit confirmation — executes payment against the Juspay **sandbox** via the official [`juspay-mcp`](https://github.com/juspay/juspay-mcp) server. The agent supports four payment methods (new card, saved card, UPI intent, UPI QR), tracks order status, and can process refunds.

## Architecture

Project root: `~/Documents/code/shopping-agent/`

### Backend — `backend/` (Python 3.11+, FastAPI, claude-agent-sdk)

The agent loop runs on the **Claude Agent SDK** (`claude-agent-sdk`), one agent session per chat session, with two tool sources:

1. **juspay-mcp** — attached as an external MCP server, run via Docker (`juspaydotin/juspay-mcp:latest`, stdio transport). Configuration via env vars:
   - `JUSPAY_API_KEY`, `JUSPAY_MERCHANT_ID`
   - `JUSPAY_ENV=sandbox`, `JUSPAY_MCP_TYPE=CORE`

   Tools used: `create_order`, `create_txn`, `order_status_api`, `create_refund`, `create_customer`, `get_customer`, `add_card`, `list_cards`, `get_saved_payment_methods`, `upi_intent`.

2. **In-process custom tools** (via the SDK's `create_sdk_mcp_server`):
   - `search_products(query, filters)` — search the catalog
   - `get_product(product_id)` — product detail
   - `add_to_cart(product_id, qty)` / `remove_from_cart(product_id)` / `view_cart()`
   - `checkout_summary()` — totals the cart and mints an idempotent local order ID
   - `request_card_entry(order_id, card_token?)` — emits a structured UI event telling the frontend to render a card (or CVV-only) form; returns immediately
   - `record_order(...)` / `list_orders()` — local order records
   - `get_payment_result(order_id)` — reads the outcome of a direct-path payment (see Payment flows)

**Storage:** SQLite — `products` (seeded, ~25 items across a few categories, INR prices), `orders` (local record: order_id, items, amount, juspay_order_id, status, txn refs), `carts` (per session).

**API:**
- `POST /chat` — user message in, SSE stream out (assistant text deltas + structured tool events for product cards, cart, payment forms, QR)
- `POST /pay/card` — direct card-payment path (see below); body: order_id + card fields or card_token + CVV
- `GET /orders` — list local orders

The backend also holds its **own MCP client connection** to juspay-mcp (in addition to the agent's) so `POST /pay/card` can call `create_txn` without card data entering the LLM context.

### Frontend — `frontend/` (React + Vite)

Chat UI with:
- Streaming assistant messages
- Structured renderings from tool events: product cards, cart sidebar, payment-method picker, card/CVV form, UPI QR code (rendered client-side from the intent URL), order-status chips
- An explicit "Confirm payment of ₹X" moment before any payment executes

## Payment flows

After the user confirms the cart total in chat, the agent calls `create_order`, then asks how the user wants to pay. The frontend renders a payment-method picker: **New card / Saved card / UPI app / UPI QR**.

### A. New card
1. Agent calls `request_card_entry(order_id)` → frontend renders card form (number, expiry, CVV, optional "save card").
2. Form submits to `POST /pay/card` — card data flows browser → backend → juspay-mcp `create_txn`. **Raw card data never enters the LLM context.**
3. Backend records the txn result; when `POST /pay/card` returns, the frontend posts a synthetic user message to `POST /chat` ("Payment submitted for order <id> — check the result"), and the agent calls `get_payment_result` + polls `order_status_api` to a terminal state.
4. If "save card" was checked: backend provisions the customer (`create_customer`) and calls `add_card`.

**Customer model:** the prototype is single-user — one default Juspay customer per installation, provisioned lazily on first "save card" and its ID persisted in SQLite.

### B. Saved card
1. Agent calls `get_saved_payment_methods` / `list_cards` for the default customer and shows masked cards in chat.
2. User picks one → agent calls `request_card_entry(order_id, card_token)` → CVV-only form → same `POST /pay/card` path with token + CVV → `create_txn`.
3. Same result/polling path as flow A. (Card tokens may pass through the LLM; raw PANs may not.)

### C. UPI intent (mobile deep-link)
1. Agent calls `upi_intent` for the order → receives the `upi://pay...` intent URL.
2. Frontend renders an "Open UPI app" button; agent polls `order_status_api` until terminal.

### D. UPI QR (desktop)
Same `upi_intent` call; frontend renders the intent URL as a QR code in chat; user scans with any UPI app; agent polls status.

**Status polling:** one shared backend poller — poll `order_status_api` every few seconds with a ~5-minute timeout; the agent reports the terminal state (`CHARGED`, failure, or timeout) in chat and records it locally.

## Guardrails

- Backend **refuses to start** payment tooling if `JUSPAY_ENV != sandbox`.
- System prompt mandates explicit user confirmation of the exact total before any payment execution; the payment-method picker only appears after that confirmation.
- One payment attempt per local order ID; retries mint a new txn against the same Juspay order.
- Raw card data is confined to the `POST /pay/card` path (browser → backend → MCP); it never appears in chat, LLM context, or logs.

## Refunds

User asks in chat → agent looks up the order locally, restates the amount, asks for confirmation → `create_refund` → verifies via `order_status_api` → updates the local record and reports.

## Error handling

- **Payment failure:** agent reports the failure reason and offers a retry (new txn, same order) or a different payment method.
- **MCP server down / tool errors:** surfaced as a friendly chat error with a suggestion to retry; backend health check pings the MCP connection at startup.
- **Poll timeout:** reported as "payment pending" with the order ID; user can ask the agent to re-check later.
- **Refund validation:** refunds only allowed against locally recorded orders in a `CHARGED` state.

## Testing

- **pytest** unit tests: catalog search, cart operations, checkout summary/order-ID idempotency, orders store, sandbox-only guard.
- **Integration test:** agent loop against a **mocked juspay-mcp** (fake MCP server implementing the used tools) covering the happy path for each of the four payment flows and a refund.
- **Acceptance:** manual end-to-end run against the real Juspay sandbox with test cards / UPI simulation.

## Prerequisites

- Juspay sandbox merchant credentials (API key + merchant ID) from the sandbox portal self-signup (`sandbox.portal.juspay.in/selfSignUp`).
- Docker available locally (for `juspaydotin/juspay-mcp:latest`).
- `ANTHROPIC_API_KEY` for the agent.

## Out of scope (YAGNI)

- Real product catalog integrations, inventory, shipping.
- Production hardening, PCI compliance, auth/multi-user accounts.
- Spend limits beyond the confirmation gate (explicitly deferred by user).
- UPI collect (VPA entry) — only intent/QR variants are in scope.
