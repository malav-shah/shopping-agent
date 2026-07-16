"""In-memory fake of JuspayClient for unit tests. Scriptable per-test."""
from __future__ import annotations


class FakeJuspay:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.orders: dict[str, str] = {}          # order_id -> status
        self.fail_next_txn = False
        self.error_on_tool: str | None = None     # simulate MCP/transport-level error for one tool

    async def start(self):  # interface parity
        pass

    async def stop(self):
        pass

    async def call(self, tool: str, args: dict) -> dict:
        self.calls.append((tool, args))
        if self.error_on_tool == tool:
            self.error_on_tool = None
            return {"raw": "boom", "is_error": True}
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
