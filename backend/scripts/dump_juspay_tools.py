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
