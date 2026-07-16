"""Settings loading with a hard sandbox-only guard."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str
    juspay_api_key: str
    juspay_merchant_id: str
    juspay_env: str
    db_path: str
    gemini_model: str = "gemini-2.5-flash"
    # Optional full command line to run juspay-mcp (e.g. from source when Docker
    # is unavailable): "path/to/python path/to/juspay_mcp/stdio.py". Empty = Docker.
    juspay_mcp_cmd: str = ""


def load_settings(env: Mapping[str, str]) -> Settings:
    juspay_env = env.get("JUSPAY_ENV", "sandbox")
    if juspay_env != "sandbox":
        raise ConfigError(
            "This prototype only runs against the Juspay sandbox. "
            f"JUSPAY_ENV must be 'sandbox', got '{juspay_env}'."
        )
    missing = [k for k in ("GEMINI_API_KEY", "JUSPAY_API_KEY", "JUSPAY_MERCHANT_ID") if not env.get(k)]
    if missing:
        raise ConfigError(f"Missing required env vars: {', '.join(missing)}")
    return Settings(
        gemini_api_key=env["GEMINI_API_KEY"],
        juspay_api_key=env["JUSPAY_API_KEY"],
        juspay_merchant_id=env["JUSPAY_MERCHANT_ID"],
        juspay_env=juspay_env,
        db_path=env.get("SHOPPING_AGENT_DB", "shopping_agent.db"),
        gemini_model=env.get("GEMINI_MODEL", "gemini-2.5-flash"),
        juspay_mcp_cmd=env.get("JUSPAY_MCP_CMD", ""),
    )
