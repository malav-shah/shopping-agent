"""Agent session management: one Gemini chat (history + function-calling loop)
per chat session.

Shop tools run in-process (app.shop_tools handlers). Juspay tools are declared
to Gemini from the reconciled live schemas and dispatched through the shared
backend JuspayClient MCP connection — the agent no longer spawns its own
juspay-mcp subprocess.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3

from google import genai
from google.genai import errors as gerrors
from google.genai import types as gtypes

from app.config import Settings
from app.events import push
from app.shop_tools import make_shop_tools

MAX_STEPS = 24  # tool-call rounds per user turn
RATE_LIMIT_BACKOFFS = [15, 30, 60]  # seconds to sleep on consecutive 429s

SYSTEM_PROMPT_TEMPLATE = """You are a shopping assistant for a demo store, with the ability to take
payments through Juspay's SANDBOX. Prices are in INR. The Juspay merchant_id is
"{merchant_id}" — pass it wherever a juspay tool requires merchant_id.

## Shopping
- Use shop tools (search_products, get_product, add_to_cart, ...) to help the user find
  products and manage their cart. The UI renders product cards and the cart automatically.

## Payment protocol (follow EXACTLY, in order)
1. When the user wants to buy: call checkout_summary, then state the exact total
   ("Your total is ₹X for ...") and ask the user to confirm. NEVER proceed without an
   explicit yes to that exact amount.
2. After confirmation: call create_order_juspay with: order_id from checkout_summary,
   amount as a decimal STRING (e.g. total 7999 -> "7999.00"), currency "INR",
   customer_id "shopping_agent_user", customer_email "shopper@example.com",
   customer_phone "9999999999", return_url "http://localhost:5173/payment-return".
3. Call offer_payment_methods(order_id) and ask how they'd like to pay.
4. Per method:
   - "new card": call request_card_entry(order_id). Card details go straight to the
     backend — you will NEVER see card numbers, and you must NEVER ask for them in chat.
     When you receive a "Payment submitted" message, call get_payment_result(order_id),
     then wait_for_payment(order_id). If get_payment_result contains an
     authentication/redirect URL (3DS/VBV), share that URL with the user as a link and
     tell them to complete authentication there, then wait_for_payment.
   - "saved card": call list_cards_juspay / get_saved_payment_methods for customer
     "shopping_agent_user", present the masked cards, then
     request_card_entry(order_id, card_token=<chosen>). Then as above.
   - "upi intent": call upi_intent with the order_id and merchant_id. Find the UPI
     intent link in the response (often under payment.authentication.url or in
     sdk_params — if only sdk_params are present, construct
     "upi://pay?pa=<vpa>&pn=<name>&am=<amount>&tr=<txn ref>&cu=INR" from them). Then call
     show_upi(order_id, intent_url, variant="intent"), tell the user to tap the button,
     then wait_for_payment(order_id).
   - "upi qr": same as upi intent but variant="qr"; tell the user to scan the QR.
5. Report the final status plainly. CHARGED = paid. On failure, explain and offer a retry
   (a new payment on the SAME order_id) or another method.

## Refunds
When asked to refund: list_orders / check_refundable first. If refundable, restate the
amount and get explicit confirmation, then call create_refund_juspay with the order_id,
a unique_request_id (use the order_id + "_r1"), and the amount as a decimal string
(e.g. "7999.00"). Verify with order_status_api_juspay and report.

## Rules
- This is a SANDBOX. Never claim real money moved.
- Never ask for or repeat card numbers or CVVs in chat.
- One payment flow at a time; keep responses short and friendly.
"""

# Declarations for the juspay-mcp tools the agent may call, hand-written from the
# live schemas (scripts/dump_juspay_tools.py, verified 2026-07-17).
_S = {"type": "string"}
JUSPAY_TOOL_DECLS: list[dict] = [
    {"name": "create_order_juspay",
     "description": "Create a Juspay order. Amount is a decimal string like '100.00'.",
     "schema": {"type": "object",
                "properties": {"order_id": _S, "amount": _S, "currency": _S, "customer_id": _S,
                               "customer_email": _S, "customer_phone": _S, "return_url": _S},
                "required": ["order_id", "amount", "currency", "customer_id",
                             "customer_email", "customer_phone", "return_url"]}},
    {"name": "order_status_api_juspay",
     "description": "Get the current status of a Juspay order.",
     "schema": {"type": "object", "properties": {"order_id": _S}, "required": ["order_id"]}},
    {"name": "upi_intent",
     "description": "Create a UPI intent transaction for an order; the response contains the UPI link/params.",
     "schema": {"type": "object",
                "properties": {"order_id": _S, "merchant_id": _S, "upi_app": _S},
                "required": ["order_id", "merchant_id"]}},
    {"name": "create_refund_juspay",
     "description": "Refund a Juspay order. Amount is a decimal string like '100.00'.",
     "schema": {"type": "object",
                "properties": {"order_id": _S, "unique_request_id": _S, "amount": _S},
                "required": ["order_id", "unique_request_id", "amount"]}},
    {"name": "create_customer_juspay",
     "description": "Create a Juspay customer.",
     "schema": {"type": "object",
                "properties": {"object_reference_id": _S, "mobile_number": _S, "email_address": _S},
                "required": ["object_reference_id", "mobile_number", "email_address"]}},
    {"name": "get_customer_juspay",
     "description": "Fetch a Juspay customer.",
     "schema": {"type": "object", "properties": {"customer_id": _S}, "required": ["customer_id"]}},
    {"name": "list_cards_juspay",
     "description": "List a customer's saved cards (masked, with card tokens).",
     "schema": {"type": "object", "properties": {"customer_id": _S}, "required": ["customer_id"]}},
    {"name": "get_saved_payment_methods",
     "description": "List a customer's saved payment methods.",
     "schema": {"type": "object", "properties": {"customer_id": _S}, "required": ["customer_id"]}},
]
JUSPAY_TOOL_NAMES = {d["name"] for d in JUSPAY_TOOL_DECLS}

_GEMINI_TYPES = {"string": gtypes.Type.STRING, "integer": gtypes.Type.INTEGER,
                 "boolean": gtypes.Type.BOOLEAN, "number": gtypes.Type.NUMBER}


def _gemini_schema(json_schema: dict) -> gtypes.Schema | None:
    """Convert our flat object JSON schemas to a Gemini Schema (None for no-arg tools)."""
    props = json_schema.get("properties") or {}
    if not props:
        return None
    return gtypes.Schema(
        type=gtypes.Type.OBJECT,
        properties={k: gtypes.Schema(type=_GEMINI_TYPES[v["type"]],
                                     description=v.get("description"))
                    for k, v in props.items()},
        required=json_schema.get("required") or None,
    )


class AgentSession:
    def __init__(self, session_id: str, conn: sqlite3.Connection, juspay, settings: Settings):
        self.session_id = session_id
        self.lock = asyncio.Lock()  # one turn at a time per session
        self.juspay = juspay
        self.shop_tools = make_shop_tools(session_id, conn, juspay)
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.model = settings.gemini_model
        self.history: list[gtypes.Content] = []

        declarations = [
            gtypes.FunctionDeclaration(name=t.name, description=t.description,
                                       parameters=_gemini_schema(t.input_schema))
            for k, t in self.shop_tools.items() if not k.startswith("_")
        ] + [
            gtypes.FunctionDeclaration(name=d["name"], description=d["description"],
                                       parameters=_gemini_schema(d["schema"]))
            for d in JUSPAY_TOOL_DECLS
        ]
        self.config = gtypes.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT_TEMPLATE.format(merchant_id=settings.juspay_merchant_id),
            tools=[gtypes.Tool(function_declarations=declarations)],
            # gemini-2.5-flash can burn the whole response on internal thinking and
            # return zero parts in tool-calling loops; disable thinking here.
            thinking_config=gtypes.ThinkingConfig(thinking_budget=0),
        )

    async def _generate(self):
        """generate_content with retry on free-tier 429 rate limits."""
        for i, backoff in enumerate([*RATE_LIMIT_BACKOFFS, None]):
            try:
                return await self.client.aio.models.generate_content(
                    model=self.model, contents=self.history, config=self.config)
            except gerrors.APIError as e:
                if e.code != 429 or backoff is None:
                    raise
                push(self.session_id, {"type": "text",
                                       "text": f"(rate limited — retrying in {backoff}s…)"})
                await asyncio.sleep(backoff)

    async def _dispatch(self, name: str, args: dict) -> dict | list:
        if not name.startswith("_") and name in self.shop_tools:
            result = await self.shop_tools[name].handler(args)
            return json.loads(result["content"][0]["text"])
        if name in JUSPAY_TOOL_NAMES:
            return await self.juspay.call(name, args)
        return {"error": f"unknown tool: {name}"}

    async def run_turn(self, user_message: str) -> None:
        """Send one user turn; stream agent output into the session's event queue."""
        try:
            self.history.append(gtypes.Content(role="user", parts=[gtypes.Part(text=user_message)]))
            empty_retries = 0
            for _ in range(MAX_STEPS):
                resp = await self._generate()
                content = resp.candidates[0].content
                if not content or not content.parts:
                    # Rare empty response; retry once without polluting history.
                    if empty_retries < 1:
                        empty_retries += 1
                        continue
                    push(self.session_id, {"type": "error",
                                           "text": "The agent returned an empty response — please try again."})
                    break
                self.history.append(content)
                calls = []
                for part in content.parts:
                    if part.text:
                        push(self.session_id, {"type": "text", "text": part.text})
                    if part.function_call:
                        calls.append(part.function_call)
                if not calls:
                    break
                response_parts = []
                for fc in calls:
                    try:
                        result = await self._dispatch(fc.name, dict(fc.args or {}))
                    except Exception as e:  # tool errors go back to the model, not the user
                        result = {"error": str(e)}
                    if not isinstance(result, dict):
                        result = {"result": result}
                    response_parts.append(
                        gtypes.Part.from_function_response(name=fc.name, response=result))
                self.history.append(gtypes.Content(role="user", parts=response_parts))
            else:
                push(self.session_id, {"type": "error",
                                       "text": "The agent hit its step limit for this turn."})
        except Exception as e:
            push(self.session_id, {"type": "error", "text": f"Agent error: {e}"})
        finally:
            push(self.session_id, {"type": "done"})
