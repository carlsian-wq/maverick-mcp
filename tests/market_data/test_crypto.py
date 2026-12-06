"""Offline tests for the 24/7 calendar and optional public CCXT provider."""

import builtins
import sys
from datetime import UTC, date, datetime, time, timedelta
from types import ModuleType
from typing import Any

import pandas as pd
import pytest

from maverick.market_data.crypto import (
    CRYPTO_CALENDAR,
    CCXTFetcher,
    parse_ccxt_symbol,
)
from maverick.platform.config import HttpSettings
from maverick.platform.http import reset_breakers


@pytest.fixture(autouse=True)
def _reset_ccxt_breakers():
    reset_breakers()
    yield
    reset_breakers()


def _milliseconds(day: date, hour: int = 0) -> int:
    return int(datetime.combine(day, time(hour), UTC).timestamp() * 1000)


def _row(day: date, close: float = 100.0, hour: int = 0) -> list[float]:
    return [
        _milliseconds(day, hour),
        close - 1,
        close + 1,
        close - 2,
        close,
        12.5,
    ]


def test_crypto_calendar_includes_weekends_in_utc():
    start = date(2026, 11, 1)  # Sunday
    end = date(2026, 11, 7)  # Saturday
    assert CRYPTO_CALENDAR(start, end) == [
        start + timedelta(days=offset) for offset in range(7)
    ]
    assert CRYPTO_CALENDAR.tz is UTC


def test_parse_ccxt_symbol_normalizes_exchange_and_pair():
    assert parse_ccxt_symbol("binance:btc/usdt") == ("binance", "BTC/USDT")


@pytest.mark.parametrize(
    "symbol",
    [
        "BTC/USDT",
        "BINANCE:BTC-USDT",
        "BINANCE:BTC/USDT:USDT",
        "BINANCE:BTC /USDT",
        "BINANCE:BTC/",
        "THIS-EXCHANGE:BTC/USDT",
        "BINANCE:" + "A" * 25 + "/USDT",
    ],
)
def test_parse_ccxt_symbol_rejects_noncanonical_or_oversized_input(symbol):
    with pytest.raises(ValueError, match="use EXCHANGE:BASE/QUOTE"):
        parse_ccxt_symbol(symbol)


async def test_missing_ccxt_extra_is_actionable_and_does_not_use_breaker(monkeypatch):
    real_import = builtins.__import__

    def import_without_ccxt(name, *args, **kwargs):
        if name == "ccxt":
            raise ImportError("No module named 'ccxt'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_ccxt)
    fetcher = CCXTFetcher()
    for _ in range(2):
        with pytest.raises(RuntimeError, match="uv sync --extra crypto"):
            await fetcher.info("BINANCE:BTC/USDT")


async def test_default_factory_uses_public_config_and_timeout(monkeypatch):
    captured = {}

    class Exchange:
        def __init__(self, config):
            captured.update(config)

        def fetch_ticker(self, pair):
            assert pair == "BTC/USDT"
            return {"last": 105.0, "open": 100.0, "baseVolume": 12.5}

    module: Any = ModuleType("ccxt")
    module.binance = Exchange
    monkeypatch.setitem(sys.modules, "ccxt", module)
    fetcher = CCXTFetcher(http_settings=HttpSettings(timeout_seconds=12.5))

    info = await fetcher.info("BINANCE:BTC/USDT")

    assert captured == {"enableRateLimit": True, "timeout": 12_500}
    assert info == {"currentPrice": 105.0, "previousClose": 100.0, "volume": 12.5}


async def test_info_uses_close_and_change_when_last_and_open_are_absent():
    class Exchange:
        def fetch_ticker(self, pair):
            return {"close": 105.0, "change": 5.0, "baseVolume": 0.25}

    fetcher = CCXTFetcher(exchange_factory=lambda exchange_id: Exchange())
    info = await fetcher.info("BINANCE:BTC/USDT")
    assert info == {"currentPrice": 105.0, "previousClose": 100.0, "volume": 0.25}


async def test_history_paginates_and_uses_an_exclusive_end_date():
    start, end = date(2026, 11, 1), date(2026, 11, 4)
    calls = []

    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            calls.append((pair, timeframe, since, limit))
            if since == _milliseconds(start):
                return [_row(start, 101), _row(date(2026, 11, 2), 102)]
            assert since == _milliseconds(date(2026, 11, 3))
            return [
                _row(date(2026, 11, 3), 103),
                _row(end, 999),  # The exclusive provider boundary must be removed.
            ]

    fetcher = CCXTFetcher(exchange_factory=lambda exchange_id: Exchange(), page_limit=2)
    result = await fetcher.history("BINANCE:BTC/USDT", start, end)

    assert list(result.index) == [
        pd.Timestamp(date(2026, 11, day)) for day in (1, 2, 3)
    ]
    assert result.Close.tolist() == [101, 102, 103]
    assert result.Volume.tolist() == [12.5, 12.5, 12.5]
    assert calls == [
        ("BTC/USDT", "1d", _milliseconds(start), 2),
        ("BTC/USDT", "1d", _milliseconds(date(2026, 11, 3)), 2),
    ]


async def test_history_normalizes_candle_timestamps_to_utc_dates():
    day = date(2026, 11, 1)

    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            return [_row(day, 101), _row(day, 102, hour=1)]

    fetcher = CCXTFetcher(exchange_factory=lambda exchange_id: Exchange())
    result = await fetcher.history("BINANCE:BTC/USDT", day, date(2026, 11, 2))

    assert len(result) == 1
    assert result.index[0] == datetime(2026, 11, 1)
    assert result.Close.tolist() == [102]


async def test_history_rejects_pagination_that_does_not_advance():
    start = date(2026, 11, 1)

    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            return [_row(start)]

    fetcher = CCXTFetcher(exchange_factory=lambda exchange_id: Exchange())
    with pytest.raises(ValueError, match="pagination did not advance"):
        await fetcher.history("BINANCE:BTC/USDT", start, date(2026, 11, 3))


async def test_history_rejects_intraday_and_empty_ranges_without_network():
    class Exchange:
        def fetch_ohlcv(self, *args):
            raise AssertionError("network must not be called")

    fetcher = CCXTFetcher(exchange_factory=lambda exchange_id: Exchange())
    day = date(2026, 11, 1)
    with pytest.raises(ValueError, match="only the 1d interval"):
        await fetcher.history("BINANCE:BTC/USDT", day, day, interval="1h")
    result = await fetcher.history("BINANCE:BTC/USDT", day, day)
    assert result.empty
    assert list(result.columns) == ["Open", "High", "Low", "Close", "Volume"]
