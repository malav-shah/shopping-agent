"""Agent session management: one ClaudeSDKClient per chat session."""
from __future__ import annotations

import asyncio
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
2. After confirmation: call mcp__juspay__create_order_juspay with: order_id from
   checkout_summary, amount as a decimal STRING (e.g. total 7999 -> "7999.00"),
   currency "INR", customer_id "shopping_agent_user",
   customer_email "shopper@example.com", customer_phone "9999999999",
   return_url "http://localhost:5173/payment-return".
3. Call offer_payment_methods(order_id) and ask how they'd like to pay.
4. Per method:
   - "new card": call request_card_entry(order_id). Card details go straight to the
     backend — you will NEVER see card numbers, and you must NEVER ask for them in chat.
     When you receive a "Payment submitted" message, call get_payment_result(order_id),
     then wait_for_payment(order_id). If get_payment_result contains an
     authentication/redirect URL (3DS/VBV), share that URL with the user as a link and
     tell them to complete authentication there, then wait_for_payment.
   - "saved card": call mcp__juspay__list_cards_juspay / get_saved_payment_methods for
     customer "shopping_agent_user", present the masked cards, then
     request_card_entry(order_id, card_token=<chosen>). Then as above.
   - "upi intent": call mcp__juspay__upi_intent with the order_id and merchant_id. Find
     the UPI intent link in the response (often under payment.authentication.url or in
     sdk_params — if only sdk_params are present, construct
     "upi://pay?pa=<vpa>&pn=<name>&am=<amount>&tr=<txn ref>&cu=INR" from them). Then call
     show_upi(order_id, intent_url, variant="intent"), tell the user to tap the button,
     then wait_for_payment(order_id).
   - "upi qr": same as upi intent but variant="qr"; tell the user to scan the QR.
5. Report the final status plainly. CHARGED = paid. On failure, explain and offer a retry
   (a new payment on the SAME order_id) or another method.

## Refunds
When asked to refund: list_orders / check_refundable first. If refundable, restate the
amount and get explicit confirmation, then call mcp__juspay__create_refund_juspay with the
order_id, a unique_request_id (use the order_id + "_r1"), and the amount as a decimal
string (e.g. "7999.00"). Verify with mcp__juspay__order_status_api_juspay and report.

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
    "mcp__juspay__create_order_juspay", "mcp__juspay__order_status_api_juspay",
    "mcp__juspay__upi_intent", "mcp__juspay__create_refund_juspay",
    "mcp__juspay__create_customer_juspay", "mcp__juspay__get_customer_juspay",
    "mcp__juspay__list_cards_juspay", "mcp__juspay__get_saved_payment_methods",
]


def juspay_stdio_config(settings: Settings) -> dict:
    """Agent-side juspay-mcp config: JUSPAY_MCP_CMD (source run) if set, else Docker."""
    env = {
        "JUSPAY_API_KEY": settings.juspay_api_key,
        "JUSPAY_MERCHANT_ID": settings.juspay_merchant_id,
        "JUSPAY_ENV": settings.juspay_env,
        "JUSPAY_MCP_TYPE": "CORE",
    }
    if getattr(settings, "juspay_mcp_cmd", ""):
        import shlex

        parts = shlex.split(settings.juspay_mcp_cmd)
        return {"type": "stdio", "command": parts[0], "args": parts[1:], "env": env}
    return {
        "type": "stdio",
        "command": "docker",
        "args": ["run", "--pull=always", "--rm", "-i",
                 "-e", "JUSPAY_API_KEY", "-e", "JUSPAY_MERCHANT_ID",
                 "-e", "JUSPAY_ENV", "-e", "JUSPAY_MCP_TYPE",
                 "juspaydotin/juspay-mcp:latest"],
        "env": env,
    }


class AgentSession:
    def __init__(self, session_id: str, conn: sqlite3.Connection, juspay, settings: Settings,
                 juspay_mcp_config: dict | None = None):
        self.session_id = session_id
        self.lock = asyncio.Lock()  # one turn at a time per session
        options = ClaudeAgentOptions(
            system_prompt=SYSTEM_PROMPT_TEMPLATE.format(merchant_id=settings.juspay_merchant_id),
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
        try:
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
        except Exception as e:
            push(self.session_id, {"type": "error", "text": f"Agent error: {e}"})
        finally:
            push(self.session_id, {"type": "done"})
