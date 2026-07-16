# Shopping Agent (Juspay MCP prototype)

Chat-first shopping agent that executes **Juspay sandbox** payments via the official
[juspay-mcp](https://github.com/juspay/juspay-mcp) server. Internal prototype — not
production, not PCI-audited. Sandbox only (the backend refuses to boot otherwise).

## Prerequisites
- Docker running (pulls `juspaydotin/juspay-mcp:latest`)
- Node 20+, Python 3.11+, [uv](https://docs.astral.sh/uv/)
- Claude Code CLI: `npm install -g @anthropic-ai/claude-code`
- `ANTHROPIC_API_KEY`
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
cd backend && uv run pytest -m "not integration"      # unit tests, no creds needed
cd backend && uv run pytest tests/integration -m integration  # needs ANTHROPIC_API_KEY
```

## Payment flows
New card / saved card (CVV) → the form posts directly to `POST /pay/card` (card data never
enters the LLM context). UPI intent → deep-link button. UPI QR → scan to pay.
Refunds: ask the agent ("refund my last order").

Sandbox test cards: see the Juspay docs (test card numbers section) at https://juspay.io/in/docs

## First-run checklist (needs your sandbox credentials)
- **3DS/VBV**: sandbox card payments may return PENDING_VBV with an authentication URL;
  the agent will share the link — complete it in the browser, then the status poll resolves.
- **Docker startup**: each new chat session starts its own juspay-mcp Docker container with
  `--pull=always` (slow first turn per session; containers exit with the backend). Remove
  `--pull=always` in `app/agent.py` and `app/juspay_client.py` for faster local restarts.

1. **Schema reconciliation**: `cd backend && uv run python scripts/dump_juspay_tools.py`
   prints the real juspay-mcp tool schemas. Compare field names against:
   - `app/main.py` /pay/card (`create_order`, `create_txn` payloads)
   - `app/agent.py` SYSTEM_PROMPT (create_order args, refund args)
   - `tests/integration/fake_juspay_mcp.py` (keep the fake's signatures in sync)
   Fix any mismatches (e.g. `amount` vs `order_amount`, 2- vs 4-digit expiry year), then
   re-run `uv run pytest -m "not integration"`.
2. **Manual E2E acceptance**:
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
