"""Backend-side MCP client to the juspay-mcp Docker server.

Used by POST /pay/card (so card data never enters the LLM context) and by the
wait_for_payment tool for status polling. The agent gets its *own* juspay-mcp
connection via ClaudeAgentOptions; this client is separate.
"""
from __future__ import annotations

import asyncio
import json
import shlex
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import Settings

TERMINAL_STATUSES = {"CHARGED", "AUTHORIZATION_FAILED", "AUTHENTICATION_FAILED", "JUSPAY_DECLINED"}


def _juspay_env(settings: Settings) -> dict:
    return {
        "JUSPAY_API_KEY": settings.juspay_api_key,
        "JUSPAY_MERCHANT_ID": settings.juspay_merchant_id,
        "JUSPAY_ENV": settings.juspay_env,
        "JUSPAY_MCP_TYPE": "CORE",
    }


def server_params(settings: Settings) -> StdioServerParameters:
    """Stdio params for juspay-mcp: JUSPAY_MCP_CMD (source run) if set, else Docker."""
    if settings.juspay_mcp_cmd:
        parts = shlex.split(settings.juspay_mcp_cmd)
        return StdioServerParameters(command=parts[0], args=parts[1:], env=_juspay_env(settings))
    return StdioServerParameters(
        command="docker",
        args=["run", "--pull=always", "--rm", "-i",
              "-e", "JUSPAY_API_KEY", "-e", "JUSPAY_MERCHANT_ID",
              "-e", "JUSPAY_ENV", "-e", "JUSPAY_MCP_TYPE",
              "juspaydotin/juspay-mcp:latest"],
        env=_juspay_env(settings),
    )


# Backwards-compatible alias (scripts/dump_juspay_tools.py imports this name).
docker_params = server_params


def parse_tool_text(text: str, is_error: bool) -> dict:
    """Parse a juspay-mcp tool result. The server reports API failures as plain
    text ("ERROR: Tool execution failed: ...") with isError=False, so treat that
    prefix as an error too — /pay/card must not report such a txn as submitted."""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text, "is_error": is_error or text.strip().upper().startswith("ERROR")}
    if isinstance(parsed, dict):
        return parsed
    return {"raw": parsed, "is_error": is_error}


class JuspayClient:
    """Persistent stdio MCP connection with a call lock (one connection, serialized calls).

    start() and stop() must run in the same task; use only from the FastAPI lifespan.
    """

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
            result = await asyncio.wait_for(self._session.call_tool(tool, args), timeout=30)
        text = "".join(c.text for c in result.content if getattr(c, "type", "") == "text")
        return parse_tool_text(text, bool(result.isError))

    async def list_tool_schemas(self) -> list[dict]:
        assert self._session, "JuspayClient not started"
        tools = await self._session.list_tools()
        return [{"name": t.name, "schema": t.inputSchema} for t in tools.tools]

    async def get_order_status(self, order_id: str) -> dict:
        return await self.call("order_status_api_juspay", {"order_id": order_id})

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
