"""Offline persistence tests for interval-aware UTC candles."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import Numeric, select
from sqlalchemy.orm import sessionmaker

from maverick.market_data.data import ensure_market_data_schema
from maverick.market_data.data_intraday import (
    MD_INTRADAY_BARS,
    METADATA,
    cached_intraday_range,
    commit_intraday_snapshot,
    lock_intraday_state,
    read_intraday_range,
    reserve_intraday_generation,
    write_intraday_bars,
)
from maverick.market_data.types import IntradayRefresh
from maverick.platform.config import DatabaseSettings
from maverick.platform.db import (
    create_engine_from_settings,
    ensure_schema,
    session_scope,
)


@pytest.fixture
def factory(tmp_path):
    engine = create_engine_from_settings(
        DatabaseSettings(url=f"sqlite:///{tmp_path}/intraday.db")
    )
    ensure_market_data_schema(engine)
    ensure_schema(engine, METADATA)
    return sessionmaker(bind=engine)


def _frame(start: datetime, count: int = 3, close: Decimal | None = None):
    index = pd.date_range(start, periods=count, freq="5min", tz=UTC, name="Date")
    values = [close if close is not None else Decimal(100 + i) for i in range(count)]
    return pd.DataFrame(
        {
            "Open": values,
            "High": values,
            "Low": values,
            "Close": values,
            "Volume": [Decimal("12.345678901234567891")] * count,
        },
        index=index,
    )


def test_intraday_round_trip_preserves_utc_precision_and_exclusive_end(factory):
    start = datetime(2026, 12, 6, 1, tzinfo=UTC)
    with session_scope(factory, sqlite_immediate=True) as session:
        state = lock_intraday_state(session, "BINANCE:SHIB/USDT", "5m")
        assert write_intraday_bars(session, state.series_id, _frame(start)) == 3

    with session_scope(factory) as session:
        result = read_intraday_range(
            session,
            "BINANCE:SHIB/USDT",
            "5m",
            start,
            start + timedelta(minutes=10),
        )
    assert len(result) == 2
    assert isinstance(result.index, pd.DatetimeIndex)
    assert str(result.index.tz) == "UTC"
    assert result.index.unit == "ns"
    assert result.Volume.iloc[0] == float(Decimal("12.345678901234567891"))
    for name in ("open", "high", "low", "close", "volume"):
        column = MD_INTRADAY_BARS.c[name].type
        assert isinstance(column, Numeric)
        assert (column.precision, column.scale) == (38, 18)


def test_symbol_interval_rows_are_independent(factory):
    start = datetime(2026, 12, 6, 1, tzinfo=UTC)
    with session_scope(factory, sqlite_immediate=True) as session:
        five = lock_intraday_state(session, "BINANCE:BTC/USDT", "5m")
        hour = lock_intraday_state(session, "BINANCE:BTC/USDT", "1h")
        assert five.series_id != hour.series_id
        write_intraday_bars(session, five.series_id, _frame(start))
    with session_scope(factory) as session:
        assert read_intraday_range(
            session, "BINANCE:BTC/USDT", "1h", start, start + timedelta(hours=1)
        ).empty
        assert cached_intraday_range(session, "BINANCE:BTC/USDT", "5m") == (
            start,
            start + timedelta(minutes=10),
        )


def test_only_latest_generation_can_commit_coverage_and_bars(factory):
    start = datetime(2026, 12, 6, 1, tzinfo=UTC)
    end = start + timedelta(minutes=15)
    with session_scope(factory, sqlite_immediate=True) as session:
        state = lock_intraday_state(session, "BINANCE:BTC/USDT", "5m")
        first = reserve_intraday_generation(session, state.series_id)
        second = reserve_intraday_generation(session, state.series_id)
    old = IntradayRefresh(state.series_id, first, start, end, start, end)
    new = IntradayRefresh(state.series_id, second, start, end, start, end)
    with session_scope(factory, sqlite_immediate=True) as session:
        assert not commit_intraday_snapshot(session, old, _frame(start), start)
        assert commit_intraday_snapshot(session, new, _frame(start), start)
    with session_scope(factory, sqlite_immediate=True) as session:
        state = lock_intraday_state(session, "BINANCE:BTC/USDT", "5m")
        assert state.generation == second
        assert state.coverage_start == start
        assert state.coverage_end == end
        count = session.execute(select(MD_INTRADAY_BARS)).all()
        assert len(count) == 3
