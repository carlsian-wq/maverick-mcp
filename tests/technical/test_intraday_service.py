"""Offline tests for intraday full technical analysis."""

from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from maverick.market_data.types import IntradayInterval
from maverick.technical.config import TechnicalSettings
from maverick.technical.service import TechnicalService


class StubDailyMarketData:
    """Fail if the dedicated intraday path accidentally fetches daily bars."""

    async def get_price_history(self, *args, **kwargs) -> pd.DataFrame:
        raise AssertionError("intraday analysis must not fetch daily history")


class StubIntradayMarketData:
    """Duck-typed fake for IntradayMarketDataService."""

    def __init__(self, frame: pd.DataFrame) -> None:
        self._frame = frame
        self.calls: list[dict[str, object]] = []

    async def get_intraday_history(
        self,
        symbol: str,
        interval: IntradayInterval,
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
        return self._frame


def _intraday_frame(bars: int = 250) -> pd.DataFrame:
    index = pd.date_range("2024-01-01T00:00:00Z", periods=bars, freq="h", name="Date")
    close = np.linspace(0.1, 0.2, bars)
    close[-1] = 0.123456789
    return pd.DataFrame(
        {
            "Open": close - 0.001,
            "High": close + 0.002,
            "Low": close - 0.002,
            "Close": close,
            "Volume": np.full(bars, 1_000.0),
        },
        index=index,
    )


def _service(
    frame: pd.DataFrame, settings: TechnicalSettings | None = None
) -> tuple[TechnicalService, StubIntradayMarketData]:
    intraday = StubIntradayMarketData(frame)
    service = TechnicalService(
        StubDailyMarketData(),  # ty: ignore[invalid-argument-type]  # duck-typed stub
        settings=settings,
        intraday_market_data=intraday,  # ty: ignore[invalid-argument-type]  # duck-typed stub
    )
    return service, intraday


async def test_intraday_full_analysis_metadata_precision_and_request_passthrough():
    frame = _intraday_frame()
    service, intraday = _service(frame)
    start = datetime(2023, 12, 1, 1, 2, 3)
    end = datetime(2023, 12, 2, 4, 5, 6, tzinfo=UTC)

    result = await service.get_intraday_full_analysis(
        "binance:btc/usdt", start=start, end=end
    )

    assert intraday.calls == [
        {
            "symbol": "binance:btc/usdt",
            "interval": "1h",
            "start": start,
            "end": end,
            "bars": 500,
        }
    ]
    assert result.ticker == "BINANCE:BTC/USDT"
    assert result.current_price == pytest.approx(0.123456789)
    assert result.analysis_metadata == {
        "bars_analyzed": 250,
        "interval": "1h",
        "as_of": "2024-01-11T09:00:00+00:00",
    }


async def test_intraday_levels_use_only_trailing_configured_bars():
    frame = _intraday_frame()
    settings = TechnicalSettings(sr_lookback=30)
    old = frame.index[:-30]
    tail = frame.index[-30:]
    frame.loc[old, "High"] = 1_000.0
    frame.loc[old, "Low"] = -1_000.0
    frame.loc[tail, "High"] = np.linspace(20.0, 22.0, 30)
    frame.loc[tail, "Low"] = np.linspace(2.0, 4.0, 30)
    service, _ = _service(frame, settings=settings)

    result = await service.get_intraday_full_analysis(
        "BINANCE:BTC/USDT", interval="5m", bars=250
    )

    assert result.levels.support == [2.0]
    assert result.levels.resistance == [22.0]
    assert result.levels.bars_analyzed == 30
    assert result.analysis_metadata["interval"] == "5m"


async def test_intraday_full_analysis_requires_long_sma_warmup():
    service, _ = _service(_intraday_frame(199))

    with pytest.raises(ValueError, match="Insufficient price history.*BTC/USDT"):
        await service.get_intraday_full_analysis("BINANCE:BTC/USDT", bars=199)


async def test_intraday_full_analysis_requires_configured_market_data():
    service = TechnicalService(
        StubDailyMarketData(),  # ty: ignore[invalid-argument-type]  # duck-typed stub
    )

    with pytest.raises(ValueError, match="intraday_market_data"):
        await service.get_intraday_full_analysis("BINANCE:BTC/USDT")
