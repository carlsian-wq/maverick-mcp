"""Incrementally cached, interval-aware public CCXT candle history."""

import asyncio
import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pandas as pd
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from maverick.market_data.config import IntradaySettings, get_intraday_settings
from maverick.market_data.crypto import CCXTFetcher, parse_ccxt_symbol
from maverick.market_data.data import ensure_market_data_schema
from maverick.market_data.data_intraday import (
    METADATA as INTRADAY_METADATA,
)
from maverick.market_data.data_intraday import (
    commit_intraday_snapshot,
    lock_intraday_state,
    read_intraday_range,
    reserve_intraday_generation,
)
from maverick.market_data.types import (
    INTRADAY_INTERVAL_SECONDS,
    INTRADAY_INTERVALS,
    PRICE_COLUMNS,
    IntradayInterval,
    IntradayRefresh,
    IntradaySeriesState,
)
from maverick.platform.db import ensure_schema, read_only_session_scope, session_scope


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _validate_interval(interval: str) -> IntradayInterval:
    if interval not in INTRADAY_INTERVALS:
        choices = ", ".join(INTRADAY_INTERVALS)
        raise ValueError(f"Unsupported intraday interval {interval!r}; use {choices}")
    return interval


def _step(interval: IntradayInterval) -> timedelta:
    return timedelta(seconds=INTRADAY_INTERVAL_SECONDS[interval])


def _floor(value: datetime, step: timedelta) -> datetime:
    seconds = int(step.total_seconds())
    epoch = int(value.timestamp())
    return datetime.fromtimestamp(epoch - epoch % seconds, UTC)


class IntradayMarketDataService:
    """Own continuous coverage and optimistic concurrency per symbol/interval."""

    def __init__(
        self,
        engine: Engine,
        ccxt: CCXTFetcher | None = None,
        settings: IntradaySettings | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings or get_intraday_settings()
        self._ccxt = ccxt or CCXTFetcher(intraday_page_limit=self._settings.page_limit)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._session_factory = sessionmaker(bind=engine)
        ensure_market_data_schema(engine)
        ensure_schema(engine, INTRADAY_METADATA)

    @property
    def settings(self) -> IntradaySettings:
        return self._settings

    def _resolve_range(
        self,
        interval: IntradayInterval,
        start: datetime | None,
        end: datetime | None,
        bars: int,
        now: datetime,
    ) -> tuple[datetime, datetime, datetime]:
        if not 1 <= bars <= self._settings.max_bars:
            raise ValueError(f"bars must be between 1 and {self._settings.max_bars}")
        step = _step(interval)
        current_open = _floor(now, step)
        latest_end = current_open + step
        resolved_end = latest_end if end is None else _utc(end)
        if resolved_end > latest_end:
            raise ValueError(f"end must not exceed the current {interval} candle")
        if resolved_end.timestamp() % step.total_seconds():
            raise ValueError(f"end must align to the {interval} interval")
        resolved_start = resolved_end - bars * step if start is None else _utc(start)
        if resolved_start.timestamp() % step.total_seconds():
            raise ValueError(f"start must align to the {interval} interval")
        count = (resolved_end - resolved_start) / step
        if not 1 <= count <= self._settings.max_bars:
            raise ValueError(
                f"requested range must contain 1 to {self._settings.max_bars} bars"
            )
        return resolved_start, resolved_end, current_open

    def _read(
        self,
        symbol: str,
        interval: IntradayInterval,
        start: datetime,
        end: datetime,
    ) -> pd.DataFrame:
        with read_only_session_scope(self._session_factory) as session:
            return read_intraday_range(session, symbol, interval, start, end)

    def _prepare(
        self,
        symbol: str,
        interval: IntradayInterval,
        start: datetime,
        end: datetime,
        now: datetime,
        current_open: datetime,
    ) -> IntradayRefresh | None:
        with session_scope(self._session_factory, sqlite_immediate=True) as session:
            state = lock_intraday_state(session, symbol, interval)
            return self._refresh_plan(
                state, interval, start, end, now, current_open, session
            )

    def _refresh_plan(
        self,
        state: IntradaySeriesState,
        interval: IntradayInterval,
        start: datetime,
        end: datetime,
        now: datetime,
        current_open: datetime,
        session: Session,
    ) -> IntradayRefresh | None:
        coverage_start, coverage_end = state.coverage_start, state.coverage_end
        has_coverage = coverage_start is not None and coverage_end is not None
        covered = False
        if has_coverage:
            assert coverage_start is not None and coverage_end is not None
            covered = coverage_start <= start and end <= coverage_end
        includes_current = end > current_open
        ttl = timedelta(seconds=self._settings.refresh_ttl_seconds[interval])
        fresh = (
            state.refreshed_at is not None
            and timedelta(0) <= (now - state.refreshed_at) < ttl
        )
        if covered and (not includes_current or fresh):
            return None

        fetch_start, fetch_end = start, end
        new_start, new_end = start, end
        step = _step(interval)
        if has_coverage:
            new_start, new_end = min(start, coverage_start), max(end, coverage_end)
            # Half-open ranges that share one boundary are continuous, not
            # disjoint: [a, b) followed by [b, c) has no missing candle.
            disjoint = end < coverage_start or start > coverage_end
            if disjoint:
                new_start, new_end = start, end
            elif covered:
                fetch_start = max(start, coverage_end - step)
            elif start < coverage_start and end > coverage_end:
                pass
            elif start < coverage_start:
                fetch_end = coverage_start
            else:
                fetch_start = max(start, coverage_end - step)
        if fetch_start >= fetch_end:
            return None
        generation = reserve_intraday_generation(session, state.series_id)
        return IntradayRefresh(
            state.series_id,
            generation,
            fetch_start,
            fetch_end,
            new_start,
            new_end,
        )

    @staticmethod
    def _validate(
        symbol: str,
        interval: IntradayInterval,
        frame: pd.DataFrame,
        refresh: IntradayRefresh,
        current_open: datetime,
    ) -> None:
        message = (
            f"Incomplete intraday history refresh for {symbol} {interval}; "
            "cached coverage preserved"
        )
        if frame.empty or not set(PRICE_COLUMNS) <= set(frame.columns):
            raise ValueError(message)
        if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None:
            raise ValueError(message)
        index = frame.index.tz_convert(UTC)
        step = _step(interval)
        if (
            not index.is_unique
            or not index.is_monotonic_increasing
            or index.hasnans
            or any(timestamp.to_pydatetime() < refresh.start for timestamp in index)
            or any(timestamp.to_pydatetime() >= refresh.end for timestamp in index)
            or any(
                int(timestamp.timestamp()) % int(step.total_seconds())
                for timestamp in index
            )
        ):
            raise ValueError(message)
        try:
            finite = all(
                math.isfinite(float(value))
                for name in PRICE_COLUMNS
                for value in frame[name]
            )
        except (TypeError, ValueError):
            finite = False
        if not finite:
            raise ValueError(message)

        # Every completed candle after the first supplied candle is mandatory.
        # The first may post-date the request for a newly listed market; the
        # current candle is provisional and may be absent.
        last_completed = min(
            refresh.end - step,
            current_open - step,
        )
        first = index[0].to_pydatetime()
        if first <= last_completed:
            expected = pd.date_range(first, last_completed, freq=step, tz=UTC)
            actual = index[index.to_pydatetime() <= last_completed]
            if len(actual) != len(expected) or not actual.equals(expected):
                raise ValueError(message)

    def _commit(
        self, refresh: IntradayRefresh, frame: pd.DataFrame, now: datetime
    ) -> bool:
        with session_scope(self._session_factory, sqlite_immediate=True) as session:
            return commit_intraday_snapshot(session, refresh, frame, now)

    async def get_intraday_history(
        self,
        symbol: str,
        interval: IntradayInterval,
        start: datetime | None = None,
        end: datetime | None = None,
        bars: int | None = None,
    ) -> pd.DataFrame:
        """Return public CCXT candles with incremental, generation-safe caching."""
        symbol = symbol.upper()
        parse_ccxt_symbol(symbol)
        interval = _validate_interval(interval)
        now = _utc(self._clock())
        requested_bars = self._settings.default_bars if bars is None else bars
        start, end, current_open = self._resolve_range(
            interval, start, end, requested_bars, now
        )
        refresh = await asyncio.to_thread(
            self._prepare, symbol, interval, start, end, now, current_open
        )
        if refresh is not None:
            frame = await self._ccxt.intraday_history(
                symbol, refresh.start, refresh.end, interval
            )
            self._validate(symbol, interval, frame, refresh, current_open)
            accepted = await asyncio.to_thread(self._commit, refresh, frame, now)
            if not accepted:
                raise ValueError(
                    "Intraday history refresh superseded by a newer request; retry"
                )
        return await asyncio.to_thread(self._read, symbol, interval, start, end)
