# Shopping Agent (Juspay MCP prototype)

Chat-first shopping agent that executes **Juspay sandbox** payments via the official
[juspay-mcp](https://github.com/juspay/juspay-mcp) server. Internal prototype — not
production, not PCI-audited. Sandbox only (the backend refuses to boot otherwise).

## Prerequisites
- juspay-mcp server, either:
  - Docker running (pulls `juspaydotin/juspay-mcp:latest`), or
  - a local source clone: `git clone https://github.com/juspay/juspay-mcp && cd juspay-mcp && uv sync`,
    then set `JUSPAY_MCP_CMD=<clone>/.venv/bin/python <clone>/juspay_mcp/stdio.py` in `backend/.env`
- Node 20+, Python 3.11+, [uv](https://docs.astral.sh/uv/)
- `GEMINI_API_KEY` (free at https://aistudio.google.com/apikey); model defaults to gemini-2.5-flash (`GEMINI_MODEL` to override)
- Juspay sandbox credentials: https://sandbox.portal.juspay.in/selfSignUp
- **A payment gateway configured for the sandbox merchant** (Dashboard → Payment Gateways —
  a dummy/UAT gateway is fine). Without one, every txn fails with `GATEWAY_NOT_FOUND`.

## Run
```bash
# backend
cd backend && cp .env.example .env   # fill in keys
uv sync
uv run uvicorn app.main:build_production_app --factory --port 8000

# frontend (second terminal)
cd frontend && npm install && npm run dev   # http://localhost:5173
# On a phone (same Wi-Fi): open http://<machine-ip>:5173 — the dev server
# listens on the LAN and proxies /api to the backend, so no other setup needed.
```

## Tests
```bash
cd backend && uv run pytest -m "not integration"      # unit tests, no creds needed
cd backend && uv run pytest tests/integration -m integration  # needs GEMINI_API_KEY
```

## Payment flows
New card / saved card (CVV) → the form posts directly to `POST /pay/card` (card data never
enters the LLM context). UPI intent → deep-link button. UPI QR → scan to pay.
Refunds: ask the agent ("refund my last order").

Sandbox test cards: see the Juspay docs (test card numbers section) at https://juspay.io/in/docs

## First-run checklist
- **3DS/VBV**: sandbox card payments may return PENDING_VBV with an authentication URL;
  the agent will share the link — complete it in the browser, then the status poll resolves.
- **Gemini free-tier quotas** are small per-model daily caps (e.g. 20 req/day on some
  models); the agent retries 429s with backoff, but if a model's daily quota is spent,
  point `GEMINI_MODEL` at another flash model (e.g. `gemini-3.5-flash`).
- **Docker startup** (Docker mode only): each new chat session starts its own juspay-mcp
  container with `--pull=always` (slow first turn per session). Remove `--pull=always` in
  `app/agent.py` and `app/juspay_client.py` for faster local restarts.

1. ~~**Schema reconciliation**~~ — **DONE (2026-07-17)** against the live sandbox server:
   all core tools carry a `_juspay` suffix (`create_order_juspay`, `create_txn_juspay`,
   `order_status_api_juspay`, `create_refund_juspay`, `list_cards_juspay`); amounts are
   decimal strings ("100.00"); `create_order_juspay` requires customer_email/phone and
   return_url; `create_txn_juspay` takes flattened dotted `order.*` keys plus merchant_id;
   `upi_intent` requires merchant_id. `app/main.py`, `app/agent.py`, and both fakes are
   reconciled. Verified live: order create + status work; txns blocked only by the
   gateway prerequisite above. Re-run `scripts/dump_juspay_tools.py` if juspay-mcp updates.
2. **Manual E2E acceptance** (needs the gateway configured + `GEMINI_API_KEY` in `backend/.env`):
   1. Start backend + frontend per Run above.
   2. "find me wireless headphones under ₹10,000" → product cards render.
   3. "Add the Aurora headphones" → cart sidebar updates.
   4. "Check out" → agent states the total and asks to confirm.
   5. "Yes" → payment picker renders. Choose **New card**, pay with a sandbox test card
      → status chip reaches CHARGED.
   6. Repeat with **UPI QR** → QR renders; pay per sandbox docs → CHARGED (or verify
      graceful PENDING timeout messaging).
   7. "Refund my last order" → agent confirms the amount → refund executes → status reported.
   8. `GET http://localhost:8000/orders?session_id=<sid>` shows the records.
