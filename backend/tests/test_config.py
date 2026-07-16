import pytest

from app.config import ConfigError, load_settings

GOOD_ENV = {
    "ANTHROPIC_API_KEY": "sk-ant-test",
    "JUSPAY_API_KEY": "jp_key",
    "JUSPAY_MERCHANT_ID": "jp_merchant",
    "JUSPAY_ENV": "sandbox",
}


def test_load_settings_happy_path():
    s = load_settings(GOOD_ENV)
    assert s.anthropic_api_key == "sk-ant-test"
    assert s.juspay_api_key == "jp_key"
    assert s.juspay_merchant_id == "jp_merchant"
    assert s.juspay_env == "sandbox"
    assert s.db_path == "shopping_agent.db"  # default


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
