"""Intraday frequency, annualization, and timestamp tests for the pure engine."""

from typing import Any

import pandas as pd
import pytest

pytest.importorskip("vectorbt")

from maverick.backtesting import engine
from maverick.backtesting.config import BacktestingSettings


def test_intraday_frequency_and_annualization_reach_vectorbt(monkeypatch):
    index = pd.date_range("2024-01-02 03:00", periods=4, freq="h", tz="UTC")
    frame = pd.DataFrame({"close": [100.0, 101.0, 102.0, 103.0]}, index=index)
    entries = pd.Series([True, False, False, False], index=index)
    exits = pd.Series([False, False, False, True], index=index)
    original_from_signals = engine.vbt.Portfolio.from_signals
    portfolio_kwargs: dict[str, Any] = {}
    metric_calls: list[tuple[str, str]] = []

    class PortfolioProxy:
        def __init__(self, portfolio: Any) -> None:
            self._portfolio = portfolio

        def __getattr__(self, name: str) -> Any:
            return getattr(self._portfolio, name)

        def annualized_return(self, *, year_freq: str) -> Any:
            metric_calls.append(("annualized_return", year_freq))
            return self._portfolio.annualized_return(year_freq=year_freq)

        def sharpe_ratio(self, *, year_freq: str) -> Any:
            metric_calls.append(("sharpe_ratio", year_freq))
            return self._portfolio.sharpe_ratio(year_freq=year_freq)

        def sortino_ratio(self, *, year_freq: str) -> Any:
            metric_calls.append(("sortino_ratio", year_freq))
            return self._portfolio.sortino_ratio(year_freq=year_freq)

        def calmar_ratio(self, *, year_freq: str) -> Any:
            metric_calls.append(("calmar_ratio", year_freq))
            return self._portfolio.calmar_ratio(year_freq=year_freq)

    def fake_from_signals(**kwargs: Any) -> PortfolioProxy:
        portfolio_kwargs.update(kwargs)
        return PortfolioProxy(original_from_signals(**kwargs))

    monkeypatch.setattr(engine.vbt.Portfolio, "from_signals", fake_from_signals)

    result = engine.run_backtest(
        frame,
        entries,
        exits,
        freq="1h",
        year_freq="365D",
        settings=BacktestingSettings(fees=0, slippage=0),
    )

    assert portfolio_kwargs["freq"] == "1h"
    assert portfolio_kwargs["broadcast_kwargs"] == {"wrapper_kwargs": {"freq": "1h"}}
    assert metric_calls == [
        ("annualized_return", "365D"),
        ("sharpe_ratio", "365D"),
        ("sortino_ratio", "365D"),
        ("calmar_ratio", "365D"),
    ]
    assert result.start_date == "2024-01-02T03:00:00+00:00"
    assert result.end_date == "2024-01-02T06:00:00+00:00"
    assert result.trades[0].entry_date == "2024-01-02 03:00:00+00:00"
    assert result.trades[0].duration == "0 days 03:00:00"
    assert result.metrics.avg_duration == pytest.approx(0.125)
