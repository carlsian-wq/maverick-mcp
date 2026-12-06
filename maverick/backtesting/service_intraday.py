"""Intraday backtesting orchestration for public 24/7 spot markets.

This extra-only service mirrors the primary ``BacktestingService.run_backtest``
path while leaving every daily signature and result shape unchanged. Market
data is injected, signals and metrics are reused, and OHLCV columns are
normalized to lowercase before strategy dispatch.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from maverick.backtesting import analysis, engine
from maverick.backtesting.config import BacktestingSettings, get_backtesting_settings
from maverick.backtesting.service_support import merge_parameters
from maverick.backtesting.strategies import signals as signal_dispatch
from maverick.backtesting.types import IntradayRunBacktestResult

if TYPE_CHECKING:
    from maverick.market_data.service_intraday import IntradayMarketDataService
    from maverick.market_data.types import IntradayInterval

_BAR_FREQUENCIES = {
    "1m": "1min",
    "5m": "5min",
    "15m": "15min",
    "1h": "1h",
    "4h": "4h",
}
_YEAR_FREQ = "365D"


def _parse_datetime(value: str | None, field_name: str) -> datetime | None:
    """Parse an ISO 8601 bound, treating naive values as UTC and normalizing aware ones."""
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be an ISO 8601 datetime, got {value!r}"
        ) from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


class IntradayBacktestingService:
    """Run rule-based strategies over injected timezone-aware intraday OHLCV data."""

    def __init__(
        self,
        intraday_market_data: IntradayMarketDataService,
        settings: BacktestingSettings | None = None,
    ) -> None:
        self._intraday_market_data = intraday_market_data
        self._settings = settings or get_backtesting_settings()

    @property
    def settings(self) -> BacktestingSettings:
        return self._settings

    async def _run(self, coro: Any) -> Any:
        """Apply the same timeout and error translation as the daily service."""
        try:
            return await asyncio.wait_for(
                coro, timeout=self._settings.analysis_timeout_seconds
            )
        except TimeoutError as exc:
            raise ValueError(
                "Backtesting analysis timed out after "
                f"{self._settings.analysis_timeout_seconds}s"
            ) from exc

    async def run_backtest(
        self,
        symbol: str,
        strategy: str = "sma_cross",
        interval: IntradayInterval = "1h",
        bars: int = 1000,
        start_datetime: str | None = None,
        end_datetime: str | None = None,
        initial_capital: float = 10000.0,
        fast_period: int | None = None,
        slow_period: int | None = None,
        period: int | None = None,
        oversold: float | None = None,
        overbought: float | None = None,
        signal_period: int | None = None,
        std_dev: float | None = None,
        lookback: int | None = None,
        threshold: float | None = None,
        z_score_threshold: float | None = None,
        breakout_factor: float | None = None,
    ) -> IntradayRunBacktestResult:
        async def _impl() -> IntradayRunBacktestResult:
            try:
                bar_frequency = _BAR_FREQUENCIES[interval]
            except KeyError as exc:
                supported = ", ".join(_BAR_FREQUENCIES)
                raise ValueError(
                    f"Unsupported intraday interval {interval!r}; "
                    f"expected one of: {supported}"
                ) from exc

            start = _parse_datetime(start_datetime, "start_datetime")
            end = _parse_datetime(end_datetime, "end_datetime")
            frame = await self._intraday_market_data.get_intraday_history(
                symbol,
                interval,
                start=start,
                end=end,
                bars=bars,
            )
            if frame is None or frame.empty:
                raise ValueError(
                    f"No intraday price history available for {symbol!r} "
                    f"at interval {interval}"
                )
            frame = frame.rename(columns=str.lower)
            overrides = {
                "fast_period": fast_period,
                "slow_period": slow_period,
                "period": period,
                "oversold": oversold,
                "overbought": overbought,
                "signal_period": signal_period,
                "std_dev": std_dev,
                "lookback": lookback,
                "threshold": threshold,
                "z_score_threshold": z_score_threshold,
                "breakout_factor": breakout_factor,
            }
            parameters = merge_parameters(strategy, overrides)
            entries, exits = signal_dispatch.generate_signals(
                frame, strategy, parameters
            )
            settings = (
                self._settings
                if initial_capital == self._settings.initial_capital
                else self._settings.model_copy(
                    update={"initial_capital": initial_capital}
                )
            )
            result = engine.run_backtest(
                frame,
                entries,
                exits,
                symbol=symbol,
                strategy=strategy,
                parameters=parameters,
                freq=bar_frequency,
                year_freq=_YEAR_FREQ,
                settings=settings,
            )
            return IntradayRunBacktestResult(
                **result.model_dump(),
                analysis=analysis.analyze(result),
                interval=interval,
                bar_frequency=bar_frequency,
                annualization=_YEAR_FREQ,
            )

        return await self._run(_impl())
