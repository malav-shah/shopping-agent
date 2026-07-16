import pytest

from app.config import ConfigError, load_settings

GOOD_ENV = {
    "GEMINI_API_KEY": "gm-test",
    "JUSPAY_API_KEY": "jp_key",
    "JUSPAY_MERCHANT_ID": "jp_merchant",
    "JUSPAY_ENV": "sandbox",
}


def test_load_settings_happy_path():
    s = load_settings(GOOD_ENV)
    assert s.gemini_api_key == "gm-test"
    assert s.juspay_api_key == "jp_key"
    assert s.juspay_merchant_id == "jp_merchant"
    assert s.juspay_env == "sandbox"
    assert s.db_path == "shopping_agent.db"  # default
    assert s.gemini_model == "gemini-2.5-flash"  # default


def test_gemini_model_override():
    env = {**GOOD_ENV, "GEMINI_MODEL": "gemini-2.5-pro"}
    assert load_settings(env).gemini_model == "gemini-2.5-pro"


def test_missing_gemini_key_raises():
    env = {k: v for k, v in GOOD_ENV.items() if k != "GEMINI_API_KEY"}
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        load_settings(env)


def test_rejects_non_sandbox_env():
    env = {**GOOD_ENV, "JUSPAY_ENV": "production"}
    with pytest.raises(ConfigError, match="sandbox"):
        load_settings(env)


def test_defaults_to_sandbox_when_unset():
    env = {k: v for k, v in GOOD_ENV.items() if k != "JUSPAY_ENV"}
    assert load_settings(env).juspay_env == "sandbox"


def test_missing_credentials_raise():
    env = {k: v for k, v in GOOD_ENV.items() if k != "JUSPAY_API_KEY"}
    with pytest.raises(ConfigError, match="JUSPAY_API_KEY"):
        load_settings(env)


def test_juspay_mcp_cmd_optional():
    assert load_settings(GOOD_ENV).juspay_mcp_cmd == ""
    env = {**GOOD_ENV, "JUSPAY_MCP_CMD": "/venv/bin/python /src/juspay_mcp/stdio.py"}
    assert load_settings(env).juspay_mcp_cmd == "/venv/bin/python /src/juspay_mcp/stdio.py"


def test_parse_tool_text_error_prefix():
    from app.juspay_client import parse_tool_text

    assert parse_tool_text('{"status": "NEW"}', False) == {"status": "NEW"}
    r = parse_tool_text("ERROR: Tool execution failed: Juspay API HTTPError (400): ...", False)
    assert r["is_error"] is True
    assert parse_tool_text("not json", False)["is_error"] is False
