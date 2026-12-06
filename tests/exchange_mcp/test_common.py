from datetime import UTC, datetime

import pytest

from exchange_mcp.common.config import hyperliquid_settings
from exchange_mcp.common.cursors import decode_cursor, encode_cursor
from exchange_mcp.common.errors import ExchangeError
from exchange_mcp.common.time_ranges import fill_window
from exchange_mcp.common.tools import account_tool
from exchange_mcp.common.values import decimal_text, parse_datetime


def test_naive_times_are_utc_and_window_is_validated():
    window = fill_window("2026-01-01T00:00:00", "2026-01-02T00:00:00Z")
    assert window.start == "2026-01-01T00:00:00Z"
    assert window.end == "2026-01-02T00:00:00Z"
    assert parse_datetime(None, datetime(2026, 1, 1, tzinfo=UTC)).tzinfo == UTC
    with pytest.raises(ExchangeError, match="earlier"):
        fill_window("2026-01-02T00:00:00Z", "2026-01-01T00:00:00Z")


def test_decimal_values_never_become_non_finite_payloads():
    assert decimal_text("1.2300") == "1.2300"
    with pytest.raises(ExchangeError, match="non-finite"):
        decimal_text("NaN")


def test_cursor_is_bounded_and_scoped_to_tool():
    cursor = encode_cursor("one-tool", {"skip": 100})
    assert decode_cursor(cursor, "one-tool")["skip"] == 100
    with pytest.raises(ExchangeError, match="does not belong"):
        decode_cursor(cursor, "another-tool")
    with pytest.raises(ExchangeError, match="Invalid pagination cursor"):
        decode_cursor("not-base64!", "one-tool")


async def test_expected_and_unexpected_tool_errors_have_safe_envelopes():
    expected = await account_tool("test", "read", lambda: raise_expected())
    unexpected = await account_tool("test", "read", lambda: raise_unexpected())
    assert expected["status"] == "error"
    assert expected["error"] == "safe problem"
    assert unexpected["status"] == "error"
    assert "ValueError" in unexpected["error"]
    assert "sensitive detail" not in unexpected["error"]


async def raise_expected():
    raise ExchangeError("safe problem")


async def raise_unexpected():
    raise ValueError("sensitive detail")


def test_hyperliquid_testnet_default_and_explicit_url_override(monkeypatch):
    monkeypatch.setenv("HYPERLIQUID_TESTNET", "true")
    monkeypatch.delenv("HYPERLIQUID_API_URL", raising=False)
    settings, _ = hyperliquid_settings()
    assert settings.base_url == "https://api.hyperliquid-testnet.xyz"

    monkeypatch.setenv("HYPERLIQUID_API_URL", "https://example.com")
    settings, _ = hyperliquid_settings()
    assert settings.base_url == "https://example.com"
