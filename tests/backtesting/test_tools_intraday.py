"""Dedicated intraday tool tests; importing tools remains independent of vectorbt."""

from typing import Any

import pytest

from maverick.backtesting import tools
from maverick.backtesting.types import (
    BacktestAnalysis,
    BacktestMetrics,
    IntradayRunBacktestResult,
    RiskAssessment,
    TradeQuality,
)


def _intraday_result() -> IntradayRunBacktestResult:
    return IntradayRunBacktestResult(
        symbol="BINANCE:BTC/USDT",
        strategy="sma_cross",
        parameters={"fast_period": 10, "slow_period": 20},
        metrics=BacktestMetrics(
            total_return=0.1,
            annual_return=0.2,
            sharpe_ratio=1.0,
            sortino_ratio=1.1,
            calmar_ratio=1.2,
            max_drawdown=-0.1,
            win_rate=0.5,
            profit_factor=1.5,
            expectancy=0.01,
            total_trades=2,
            winning_trades=1,
            losing_trades=1,
            avg_win=1.0,
            avg_loss=-1.0,
            best_trade=1.0,
            worst_trade=-1.0,
            avg_duration=0.5,
            kelly_criterion=0.1,
            recovery_factor=1.0,
            risk_reward_ratio=1.0,
        ),
        trades=[],
        equity_curve={"2024-01-02 03:00:00+00:00": 10000.0},
        drawdown_series={"2024-01-02 03:00:00+00:00": 0.0},
        start_date="2024-01-02T03:00:00+00:00",
        end_date="2024-01-02T06:00:00+00:00",
        initial_capital=10000.0,
        analysis=BacktestAnalysis(
            performance_grade="B",
            risk_assessment=RiskAssessment(
                risk_level="Low",
                max_drawdown=0.1,
                sortino_ratio=1.1,
                calmar_ratio=1.2,
                recovery_factor=1.0,
                risk_adjusted_return=1.0,
                downside_protection="Good",
            ),
            trade_quality=TradeQuality(quality="Good", total_trades=2, frequency="Low"),
            strengths=["Good"],
            weaknesses=[],
            recommendations=[],
            summary="Solid.",
        ),
        interval="5m",
        bar_frequency="5min",
        annualization="365D",
    )


class StubIntradayService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.error: Exception | None = None

    async def run_backtest(
        self, symbol: str, **kwargs: Any
    ) -> IntradayRunBacktestResult:
        self.calls.append((symbol, kwargs))
        if self.error is not None:
            raise self.error
        return _intraday_result()


@pytest.fixture
def intraday_service():
    stub = StubIntradayService()
    tools.configure(
        None,  # ty: ignore[invalid-argument-type]  # daily tool is not under test
        intraday_service=stub,  # ty: ignore[invalid-argument-type]
    )
    yield stub
    tools.configure(None)  # ty: ignore[invalid-argument-type]


async def test_intraday_tool_success_forwards_every_strategy_parameter(
    intraday_service,
):
    result = await tools.backtesting_run_intraday_backtest(
        "BINANCE:BTC/USDT",
        strategy="rsi",
        interval="5m",
        bars=250,
        start_datetime="2024-01-02T03:00:00Z",
        end_datetime="2024-01-03T03:00:00Z",
        initial_capital=5000,
        fast_period=8,
        slow_period=21,
        period=14,
        oversold=25,
        overbought=75,
        signal_period=9,
        std_dev=2.0,
        lookback=30,
        threshold=0.02,
        z_score_threshold=1.5,
        breakout_factor=1.2,
    )

    assert result["status"] == "success"
    assert result["interval"] == "5m"
    assert result["bar_frequency"] == "5min"
    assert result["annualization"] == "365D"
    assert result["start_date"] == "2024-01-02T03:00:00+00:00"
    assert intraday_service.calls == [
        (
            "BINANCE:BTC/USDT",
            {
                "strategy": "rsi",
                "interval": "5m",
                "bars": 250,
                "start_datetime": "2024-01-02T03:00:00Z",
                "end_datetime": "2024-01-03T03:00:00Z",
                "initial_capital": 5000,
                "fast_period": 8,
                "slow_period": 21,
                "period": 14,
                "oversold": 25,
                "overbought": 75,
                "signal_period": 9,
                "std_dev": 2.0,
                "lookback": 30,
                "threshold": 0.02,
                "z_score_threshold": 1.5,
                "breakout_factor": 1.2,
            },
        )
    ]


async def test_intraday_tool_returns_service_error_payload(intraday_service):
    intraday_service.error = ValueError("no candles")

    result = await tools.backtesting_run_intraday_backtest("BINANCE:BTC/USDT")

    assert result == {"status": "error", "error": "no candles"}


async def test_intraday_tool_unconfigured_error_is_actionable():
    tools.configure(None)  # ty: ignore[invalid-argument-type]

    result = await tools.backtesting_run_intraday_backtest("BINANCE:BTC/USDT")

    assert result["status"] == "error"
    assert "configure(service, intraday_service=...)" in result["error"]
    assert "IntradayBacktestingService" in result["error"]
