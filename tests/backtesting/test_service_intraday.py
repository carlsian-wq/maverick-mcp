"""Offline end-to-end tests for the dedicated intraday backtesting service."""

import asyncio
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("vectorbt")

from maverick.backtesting.config import BacktestingSettings
from maverick.backtesting.service_intraday import IntradayBacktestingService
from maverick.backtesting.types import IntradayRunBacktestResult, RunBacktestResult


def _make_intraday_frame(n: int = 120) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    index = pd.date_range("2024-01-02 03:00", periods=n, freq="h", tz="UTC")
    returns = rng.normal(0.0004, 0.01, n)
    close = 100 * np.cumprod(1 + returns)
    open_ = close * rng.uniform(0.99, 1.01, n)
    return pd.DataFrame(
        {
            "Open": open_,
            "High": np.maximum(open_, close) * 1.005,
            "Low": np.minimum(open_, close) * 0.995,
            "Close": close,
            "Volume": rng.integers(100, 1000, n),
        },
        index=index,
    )


class StubIntradayMarketData:
    def __init__(
        self, frame: pd.DataFrame | None = None, *, delay: float = 0.0
    ) -> None:
        self.frame = _make_intraday_frame() if frame is None else frame
        self.delay = delay
        self.calls: list[dict[str, Any]] = []

    async def get_intraday_history(
        self,
        symbol: str,
        interval: str,
        start: datetime | None = None,
        end: datetime | None = None,
        bars: int = 500,
    ) -> pd.DataFrame:
        self.calls.append(
            {
                "symbol": symbol,
                "interval": interval,
                "start": start,
                "end": end,
                "bars": bars,
            }
        )
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.frame


async def test_intraday_backtest_runs_end_to_end_with_utc_bounds_and_metadata():
    frame = _make_intraday_frame()
    market_data = StubIntradayMarketData(frame)
    service = IntradayBacktestingService(
        market_data,  # ty: ignore[invalid-argument-type]  # duck-typed market data
        settings=BacktestingSettings(fees=0, slippage=0),
    )

    result = await service.run_backtest(
        "BINANCE:BTC/USDT",
        interval="1h",
        bars=120,
        start_datetime="2024-01-02T04:00:00+01:00",
        end_datetime="2024-01-07T00:00:00",
        initial_capital=5000,
        fast_period=5,
        slow_period=20,
    )

    assert isinstance(result, IntradayRunBacktestResult)
    assert result.symbol == "BINANCE:BTC/USDT"
    assert result.initial_capital == 5000
    assert result.interval == "1h"
    assert result.bar_frequency == "1h"
    assert result.annualization == "365D"
    assert result.start_date == frame.index[0].isoformat()
    assert result.end_date == frame.index[-1].isoformat()
    assert len(result.equity_curve) == len(frame)
    assert result.parameters["fast_period"] == 5
    assert result.parameters["slow_period"] == 20
    assert not {"interval", "bar_frequency", "annualization"} & set(result.parameters)
    assert market_data.calls == [
        {
            "symbol": "BINANCE:BTC/USDT",
            "interval": "1h",
            "start": datetime(2024, 1, 2, 3, tzinfo=UTC),
            "end": datetime(2024, 1, 7, tzinfo=UTC),
            "bars": 120,
        }
    ]


async def test_intraday_backtest_rejects_empty_history_clearly():
    empty = _make_intraday_frame().iloc[0:0]
    service = IntradayBacktestingService(
        StubIntradayMarketData(empty)  # ty: ignore[invalid-argument-type]
    )

    with pytest.raises(ValueError, match="No intraday price history.*1h"):
        await service.run_backtest("BINANCE:BTC/USDT")


async def test_intraday_backtest_rejects_invalid_interval_before_fetch():
    market_data = StubIntradayMarketData()
    service = IntradayBacktestingService(
        market_data  # ty: ignore[invalid-argument-type]
    )

    with pytest.raises(ValueError, match="Unsupported intraday interval"):
        await service.run_backtest(
            "BINANCE:BTC/USDT",
            interval="2h",  # ty: ignore[invalid-argument-type]
        )
    assert market_data.calls == []


async def test_intraday_backtest_rejects_invalid_iso_datetime_before_fetch():
    market_data = StubIntradayMarketData()
    service = IntradayBacktestingService(
        market_data  # ty: ignore[invalid-argument-type]
    )

    with pytest.raises(ValueError, match="start_datetime must be an ISO 8601"):
        await service.run_backtest("BINANCE:BTC/USDT", start_datetime="not-a-datetime")
    assert market_data.calls == []


async def test_intraday_backtest_uses_daily_timeout_error_shape():
    market_data = StubIntradayMarketData(delay=0.05)
    service = IntradayBacktestingService(
        market_data,  # ty: ignore[invalid-argument-type]
        settings=BacktestingSettings(analysis_timeout_seconds=0.001),
    )

    with pytest.raises(ValueError, match="Backtesting analysis timed out"):
        await service.run_backtest("BINANCE:BTC/USDT")


def test_intraday_metadata_does_not_change_daily_result_fields():
    assert not {"interval", "bar_frequency", "annualization"} & set(
        RunBacktestResult.model_fields
    )
