"""A real stdio MCP server that fakes the juspay-mcp tools the agent uses.
Run as: python tests/integration/fake_juspay_mcp.py

Tool names/args mirror the REAL juspay-mcp server (verified 2026-07-17 via
scripts/dump_juspay_tools.py against sandbox): `_juspay`-suffixed names,
string amounts, merchant_id required on upi_intent. (create_txn_juspay's real
schema uses dotted "order.*" keys, which FastMCP signatures can't express —
irrelevant here because only the backend's /pay/card calls it, never the agent.)

Every txn succeeds; within THIS server's own ORDERS state, order_status_api_juspay
returns CHARGED after create_txn_juspay/upi_intent. That state lives in this
subprocess only — the in-process FakeJuspay used by the shop tools' polling
never sees it (see test_agent_flows.py for how the test bridges the split)."""
import json

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("juspay")
ORDERS: dict[str, str] = {}


@mcp.tool()
def create_order_juspay(
    order_id: str,
    amount: str,
    currency: str = "INR",
    customer_id: str = "",
    customer_email: str = "",
    customer_phone: str = "",
    return_url: str = "",
) -> str:
    ORDERS[order_id] = "NEW"
    return json.dumps({"order_id": order_id, "status": "NEW"})


@mcp.tool()
def create_txn_juspay(
    order_id: str = "",
    merchant_id: str = "",
    payment_method_type: str = "",
    card_number: str = "",
    card_exp_month: str = "",
    card_exp_year: str = "",
    card_security_code: str = "",
    name_on_card: str = "",
    card_token: str = "",
    save_to_locker: bool = False,
) -> str:
    ORDERS[order_id] = "CHARGED"
    return json.dumps({"order_id": order_id, "txn_id": f"txn_{order_id}", "status": "PENDING_VBV"})


@mcp.tool()
def upi_intent(order_id: str, merchant_id: str = "", upi_app: str = "",
               sdk_params: bool = True, redirect_after_payment: bool = True) -> str:
    ORDERS[order_id] = "CHARGED"  # pretend the user scans & pays instantly
    return json.dumps({"order_id": order_id,
                       "payment": {"authentication": {"url": f"upi://pay?pa=test@upi&tr={order_id}"}}})


@mcp.tool()
def order_status_api_juspay(order_id: str) -> str:
    return json.dumps({"order_id": order_id, "status": ORDERS.get(order_id, "NEW")})


@mcp.tool()
def create_refund_juspay(order_id: str, unique_request_id: str = "", amount: str = "0") -> str:
    ORDERS[order_id] = "REFUNDED"
    return json.dumps({"order_id": order_id, "status": "REFUNDED"})


@mcp.tool()
def get_saved_payment_methods(customer_id: str = "") -> str:
    return json.dumps({"cards": [{"card_token": "tok_test", "card_number": "XXXX-4242"}]})


@mcp.tool()
def list_cards_juspay(customer_id: str = "") -> str:
    return get_saved_payment_methods(customer_id)


@mcp.tool()
def create_customer_juspay(object_reference_id: str = "", mobile_number: str = "",
                           email_address: str = "") -> str:
    return json.dumps({"customer_id": object_reference_id or "shopping_agent_user", "status": "created"})


@mcp.tool()
def get_customer_juspay(customer_id: str = "") -> str:
    return json.dumps({"customer_id": customer_id or "shopping_agent_user"})


if __name__ == "__main__":
    mcp.run()
