"""Offline coverage, freshness, and validation tests for intraday history."""

import asyncio
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from maverick.market_data.config import IntradaySettings
from maverick.market_data.service_intraday import IntradayMarketDataService
from maverick.platform.config import DatabaseSettings
from maverick.platform.db import create_engine_from_settings

SYMBOL = "BINANCE:BTC/USDT"
NOW = datetime(2026, 12, 6, 1, 2, 30, tzinfo=UTC)
FREQUENCIES = {"1m": "1min", "5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h"}
SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14_400}
BASE = datetime(2026, 12, 6, 0, 45, tzinfo=UTC)


class Provider:
    def __init__(self):
        self.calls = []
        self.failure = None
        self.close_offset = 0.0

    async def intraday_history(self, symbol, start, end, interval):
        self.calls.append((symbol, start, end, interval))
        if self.failure is not None:
            raise self.failure
        index = pd.date_range(
            start, end, freq=FREQUENCIES[interval], inclusive="left", name="Date"
        )
        close = [
            100.0
            + int((timestamp - BASE).total_seconds() // SECONDS[interval])
            + self.close_offset
            for timestamp in index
        ]
        return pd.DataFrame(
            {
                "Open": close,
                "High": [value + 1 for value in close],
                "Low": [value - 1 for value in close],
                "Close": close,
                "Volume": [10.5] * len(index),
            },
            index=index,
        )


def _service(tmp_path, provider, clock):
    engine = create_engine_from_settings(
        DatabaseSettings(url=f"sqlite:///{tmp_path}/service.db")
    )
    settings = IntradaySettings(
        default_bars=4,
        max_bars=50,
        page_limit=2,
        refresh_ttl_seconds=dict.fromkeys(FREQUENCIES, 60),
    )
    return IntradayMarketDataService(
        engine, provider, settings=settings, clock=lambda: clock[0]
    )


async def test_default_range_is_cached_and_current_tail_revises_after_ttl(tmp_path):
    provider, clock = Provider(), [NOW]
    service = _service(tmp_path, provider, clock)
    first = await service.get_intraday_history(SYMBOL, "5m")
    assert len(first) == 4
    assert first.index[0] == datetime(2026, 12, 6, 0, 45, tzinfo=UTC)
    assert first.index[-1] == datetime(2026, 12, 6, 1, 0, tzinfo=UTC)
    assert provider.calls[0][1:3] == (
        datetime(2026, 12, 6, 0, 45, tzinfo=UTC),
        datetime(2026, 12, 6, 1, 5, tzinfo=UTC),
    )

    again = await service.get_intraday_history(SYMBOL, "5m")
    pd.testing.assert_frame_equal(again, first)
    assert len(provider.calls) == 1

    provider.close_offset = 50
    clock[0] += timedelta(seconds=61)
    revised = await service.get_intraday_history(SYMBOL, "5m")
    assert len(provider.calls) == 2
    assert provider.calls[-1][1:3] == (
        datetime(2026, 12, 6, 1, 0, tzinfo=UTC),
        datetime(2026, 12, 6, 1, 5, tzinfo=UTC),
    )
    assert revised.Close.iloc[-1] == first.Close.iloc[-1] + 50
    pd.testing.assert_frame_equal(revised.iloc[:-1], first.iloc[:-1])


async def test_forward_and_backward_expansion_fetch_only_uncovered_ranges(tmp_path):
    provider, clock = Provider(), [NOW]
    service = _service(tmp_path, provider, clock)
    await service.get_intraday_history(SYMBOL, "5m")

    clock[0] = datetime(2026, 12, 6, 1, 7, 30, tzinfo=UTC)
    expanded = await service.get_intraday_history(SYMBOL, "5m")
    assert len(expanded) == 4
    assert provider.calls[-1][1:3] == (
        datetime(2026, 12, 6, 1, 0, tzinfo=UTC),
        datetime(2026, 12, 6, 1, 10, tzinfo=UTC),
    )

    await service.get_intraday_history(
        SYMBOL,
        "5m",
        datetime(2026, 12, 6, 0, 30, tzinfo=UTC),
        datetime(2026, 12, 6, 1, 10, tzinfo=UTC),
    )
    assert provider.calls[-1][1:3] == (
        datetime(2026, 12, 6, 0, 30, tzinfo=UTC),
        datetime(2026, 12, 6, 0, 45, tzinfo=UTC),
    )


async def test_adjacent_backward_range_merges_half_open_coverage(tmp_path):
    provider, clock = Provider(), [NOW]
    service = _service(tmp_path, provider, clock)
    await service.get_intraday_history(SYMBOL, "5m")
    adjacent_start = datetime(2026, 12, 6, 0, 30, tzinfo=UTC)
    coverage_start = datetime(2026, 12, 6, 0, 45, tzinfo=UTC)

    adjacent = await service.get_intraday_history(
        SYMBOL, "5m", adjacent_start, coverage_start
    )
    assert len(adjacent) == 3
    assert len(provider.calls) == 2
    assert provider.calls[-1][1:3] == (adjacent_start, coverage_start)

    combined = await service.get_intraday_history(
        SYMBOL,
        "5m",
        adjacent_start,
        datetime(2026, 12, 6, 1, 0, tzinfo=UTC),
    )
    assert len(combined) == 6
    assert len(provider.calls) == 2


async def test_disjoint_request_replaces_active_coverage_but_retains_bars(tmp_path):
    provider, clock = Provider(), [NOW]
    service = _service(tmp_path, provider, clock)
    original = await service.get_intraday_history(SYMBOL, "5m")
    old_start = datetime(2026, 12, 5, 0, 0, tzinfo=UTC)
    old_end = old_start + timedelta(minutes=15)
    old = await service.get_intraday_history(SYMBOL, "5m", old_start, old_end)
    assert len(old) == 3

    # The most recent disjoint range is now active and serves from cache.
    await service.get_intraday_history(SYMBOL, "5m", old_start, old_end)
    assert len(provider.calls) == 2
    current = await service.get_intraday_history(SYMBOL, "5m")
    assert len(current) == len(original)
    assert len(provider.calls) == 3
    assert len(service._read(SYMBOL, "5m", old_start, old_end)) == 3

    # Alternating disjoint ranges refreshes each one, while physical bars remain.
    await service.get_intraday_history(SYMBOL, "5m", old_start, old_end)
    assert len(provider.calls) == 4


async def test_older_concurrent_response_cannot_replace_newer_reservation(tmp_path):
    class BlockingProvider(Provider):
        def __init__(self):
            super().__init__()
            self.reservations = 0
            self.first_started = asyncio.Event()
            self.second_started = asyncio.Event()
            self.release_first = asyncio.Event()

        async def intraday_history(self, symbol, start, end, interval):
            self.reservations += 1
            reservation = self.reservations
            if reservation == 1:
                self.first_started.set()
                await self.release_first.wait()
            else:
                self.second_started.set()
            frame = await super().intraday_history(symbol, start, end, interval)
            if reservation == 2:
                frame.loc[:, ["Open", "High", "Low", "Close"]] += 50
            return frame

    provider, clock = BlockingProvider(), [NOW]
    service = _service(tmp_path, provider, clock)
    older = asyncio.create_task(service.get_intraday_history(SYMBOL, "5m"))
    await asyncio.wait_for(provider.first_started.wait(), timeout=2)
    newer = asyncio.create_task(service.get_intraday_history(SYMBOL, "5m"))
    await asyncio.wait_for(provider.second_started.wait(), timeout=2)
    try:
        latest = await newer
    finally:
        provider.release_first.set()
    with pytest.raises(ValueError, match="superseded by a newer request"):
        await older

    cached = await service.get_intraday_history(
        SYMBOL,
        "5m",
        datetime(2026, 12, 6, 0, 45, tzinfo=UTC),
        datetime(2026, 12, 6, 1, 0, tzinfo=UTC),
    )
    pd.testing.assert_frame_equal(cached, latest.iloc[:-1])
    assert cached.Close.iloc[-1] == 152


async def test_failed_refresh_preserves_cached_snapshot(tmp_path):
    provider, clock = Provider(), [NOW]
    service = _service(tmp_path, provider, clock)
    cached = await service.get_intraday_history(SYMBOL, "5m")
    clock[0] += timedelta(seconds=61)
    provider.failure = RuntimeError("exchange unavailable")
    with pytest.raises(RuntimeError, match="exchange unavailable"):
        await service.get_intraday_history(SYMBOL, "5m")

    provider.failure = None
    # A historical subset remains readable without another provider call.
    historical = await service.get_intraday_history(
        SYMBOL,
        "5m",
        datetime(2026, 12, 6, 0, 45, tzinfo=UTC),
        datetime(2026, 12, 6, 1, 0, tzinfo=UTC),
    )
    pd.testing.assert_frame_equal(historical, cached.iloc[:-1])
    assert len(provider.calls) == 2


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"interval": "1d"}, "Unsupported intraday interval"),
        ({"interval": "5m", "bars": 0}, "bars must be between"),
        (
            {
                "interval": "5m",
                "start": datetime(2026, 12, 6, 0, 46, tzinfo=UTC),
            },
            "start must align",
        ),
        (
            {"interval": "5m", "end": datetime(2026, 12, 6, 2, 0, tzinfo=UTC)},
            "must not exceed",
        ),
    ],
)
async def test_range_validation_precedes_provider_io(tmp_path, kwargs, message):
    provider, clock = Provider(), [NOW]
    service = _service(tmp_path, provider, clock)
    with pytest.raises(ValueError, match=message):
        await service.get_intraday_history(SYMBOL, **kwargs)
    assert provider.calls == []


async def test_naive_and_aware_bounds_mean_utc(tmp_path):
    provider, clock = Provider(), [NOW]
    service = _service(tmp_path, provider, clock)
    result = await service.get_intraday_history(
        "binance:btc/usdt",
        "5m",
        datetime(2026, 12, 6, 0, 45),
        datetime.fromisoformat("2026-12-06T02:05:00+01:00"),
    )
    assert len(result) == 4
    assert str(result.index.tz) == "UTC"
    assert provider.calls[0][0] == SYMBOL


async def test_non_ccxt_symbol_is_rejected(tmp_path):
    provider, clock = Provider(), [NOW]
    service = _service(tmp_path, provider, clock)
    with pytest.raises(ValueError, match="EXCHANGE:BASE/QUOTE"):
        await service.get_intraday_history("BTC-USD", "5m")
