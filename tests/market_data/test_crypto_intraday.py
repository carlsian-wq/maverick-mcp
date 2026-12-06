"""Offline CCXT intraday pagination and transient-error tests."""

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from maverick.market_data.crypto import CCXTFetcher
from maverick.market_data.types import INTRADAY_INTERVAL_SECONDS, INTRADAY_INTERVALS

START = datetime(2026, 12, 6, tzinfo=UTC)


def _row(timestamp, close=100.0):
    return [
        int(timestamp.timestamp() * 1000),
        close - 1,
        close + 1,
        close - 2,
        close,
        12.5,
    ]


@pytest.mark.parametrize("interval", INTRADAY_INTERVALS)
async def test_intraday_paginates_every_interval_and_excludes_end(interval):
    step = timedelta(seconds=INTRADAY_INTERVAL_SECONDS[interval])
    end = START + 5 * step
    candles = [_row(START + i * step, 100 + i) for i in range(6)]
    calls = []

    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            calls.append((pair, timeframe, since, limit))
            return [row for row in candles if row[0] >= since][:limit]

    fetcher = CCXTFetcher(exchange_factory=lambda exchange_id: Exchange(), page_limit=3)
    result = await fetcher.intraday_history("BINANCE:BTC/USDT", START, end, interval)
    assert result.Close.tolist() == [100, 101, 102, 103, 104]
    assert result.index.equals(pd.date_range(START, periods=5, freq=step, tz=UTC))
    assert result.index.name == "Date"
    assert [call[2] for call in calls] == [
        int(START.timestamp() * 1000),
        int((START + 3 * step).timestamp() * 1000),
    ]
    assert {call[1] for call in calls} == {interval}


async def test_intraday_exact_page_boundary_does_not_fetch_an_empty_page():
    calls = []

    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            calls.append(since)
            return [_row(START + i * timedelta(minutes=5)) for i in range(limit)]

    fetcher = CCXTFetcher(
        exchange_factory=lambda exchange_id: Exchange(),
        page_limit=100,
        intraday_page_limit=3,
    )
    result = await fetcher.intraday_history(
        "BINANCE:BTC/USDT", START, START + timedelta(minutes=15), "5m"
    )

    assert len(result) == 3
    assert calls == [int(START.timestamp() * 1000)]


async def test_intraday_page_limit_is_independent_of_daily_pagination():
    calls = []

    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            calls.append((timeframe, limit))
            return []

    fetcher = CCXTFetcher(
        exchange_factory=lambda exchange_id: Exchange(),
        page_limit=100,
        intraday_page_limit=500,
    )
    await fetcher.history(
        "BINANCE:BTC/USDT", START.date(), (START + timedelta(days=1)).date()
    )
    await fetcher.intraday_history(
        "BINANCE:BTC/USDT", START, START + timedelta(minutes=5), "5m"
    )
    assert calls == [("1d", 100), ("5m", 500)]


async def test_intraday_deduplicates_repeated_candles():
    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            timestamp = pd.Timestamp(since, unit="ms", tz=UTC)
            return [_row(timestamp), _row(timestamp)]

    fetcher = CCXTFetcher(exchange_factory=lambda exchange_id: Exchange())
    result = await fetcher.intraday_history(
        "BINANCE:BTC/USDT", START, START + timedelta(minutes=10), "5m"
    )
    assert len(result) == 2
    assert result.index.is_unique


async def test_intraday_rejects_non_advancing_pages():
    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            return [_row(START)]

    fetcher = CCXTFetcher(exchange_factory=lambda exchange_id: Exchange())
    with pytest.raises(ValueError, match="pagination did not advance"):
        await fetcher.intraday_history(
            "BINANCE:BTC/USDT", START, START + timedelta(minutes=15), "5m"
        )


async def test_rate_limit_retries_with_bounded_exponential_backoff(monkeypatch):
    class RateLimitExceeded(Exception):
        pass

    sleeps = []
    calls = {"count": 0}

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            calls["count"] += 1
            if calls["count"] < 3:
                raise RateLimitExceeded("slow down")
            return [_row(START)]

    monkeypatch.setattr("maverick.market_data.crypto.asyncio.sleep", fake_sleep)
    fetcher = CCXTFetcher(
        exchange_factory=lambda exchange_id: Exchange(), retry_backoff_seconds=0.25
    )
    result = await fetcher.intraday_history(
        "BINANCE:BTC/USDT", START, START + timedelta(minutes=5), "5m"
    )
    assert len(result) == 1
    assert calls["count"] == 3
    assert sleeps == [0.25, 0.5]


async def test_non_retryable_exchange_error_is_immediate(monkeypatch):
    class BadSymbol(Exception):
        pass

    calls = {"count": 0}

    async def fail_sleep(seconds):
        raise AssertionError("non-retryable errors must not sleep")

    class Exchange:
        def fetch_ohlcv(self, pair, timeframe, since, limit):
            calls["count"] += 1
            raise BadSymbol("unknown pair")

    monkeypatch.setattr("maverick.market_data.crypto.asyncio.sleep", fail_sleep)
    fetcher = CCXTFetcher(exchange_factory=lambda exchange_id: Exchange())
    with pytest.raises(BadSymbol, match="unknown pair"):
        await fetcher.intraday_history(
            "BINANCE:BTC/USDT", START, START + timedelta(minutes=5), "5m"
        )
    assert calls["count"] == 1
