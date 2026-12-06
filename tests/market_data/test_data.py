"""Tests for maverick.market_data.data."""

from datetime import date
from decimal import Decimal
from typing import cast
from unittest.mock import MagicMock

import pandas as pd
import pytest
from sqlalchemy import BigInteger, Numeric, String, func, select
from sqlalchemy.orm import sessionmaker

from maverick.market_data.data import (
    MD_PRICE_BARS,
    MD_STOCKS,
    METADATA,
    _read_volume,
    cached_date_range,
    ensure_market_data_schema,
    get_or_create_stock,
    list_symbols,
    read_price_range,
    write_price_bars,
)
from maverick.market_data.types import PRICE_COLUMNS
from maverick.platform.config import DatabaseSettings
from maverick.platform.db import (
    create_engine_from_settings,
    ensure_schema,
    session_scope,
)


@pytest.fixture
def factory(tmp_path):
    settings = DatabaseSettings(url=f"sqlite:///{tmp_path}/data.db", use_pooling=True)
    engine = create_engine_from_settings(settings)
    ensure_schema(engine, METADATA)
    return sessionmaker(bind=engine)


def _bars(dates, start_value: float = 100.0) -> pd.DataFrame:
    index = pd.DatetimeIndex(dates, name="Date").as_unit("ns")
    n = len(index)
    return pd.DataFrame(
        {
            "Open": [start_value + i for i in range(n)],
            "High": [start_value + i + 1.0 for i in range(n)],
            "Low": [start_value + i - 1.0 for i in range(n)],
            "Close": [start_value + i + 0.5 for i in range(n)],
            "Volume": [1_000_000 + i for i in range(n)],
        },
        index=index,
    )


def test_write_then_read_full_range_round_trips(factory):
    dates = pd.date_range("2026-01-05", periods=5, freq="B")
    bars = _bars(dates)

    with session_scope(factory) as session:
        inserted = write_price_bars(session, "AAPL", bars)
    assert inserted == 5

    with session_scope(factory) as session:
        frame = read_price_range(session, "AAPL", dates[0].date(), dates[-1].date())

    pd.testing.assert_frame_equal(frame, bars, check_freq=False)


def test_read_price_range_index_is_nanosecond_resolution(factory):
    # pandas 3 infers a coarser unit from `date` objects; the reader pins ns so
    # cached frames match the yfinance frames they are merged with.
    dates = pd.date_range("2026-01-05", periods=3, freq="B").as_unit("us")
    with session_scope(factory) as session:
        write_price_bars(session, "NVDA", _bars(dates))

    with session_scope(factory) as session:
        frame = read_price_range(session, "NVDA", dates[0].date(), dates[-1].date())

    assert cast(pd.DatetimeIndex, frame.index).unit == "ns"


def test_overlapping_write_updates_and_returns_supplied_count(factory):
    first_dates = pd.date_range("2026-01-05", periods=5, freq="B")
    with session_scope(factory) as session:
        write_price_bars(session, "MSFT", _bars(first_dates))

    # Overlap: last 3 dates already written, plus 2 brand-new dates.
    overlap_dates = first_dates[-3:].append(
        pd.date_range("2026-01-12", periods=2, freq="B")
    )
    with session_scope(factory) as session:
        inserted = write_price_bars(
            session, "MSFT", _bars(overlap_dates, start_value=200.0)
        )
    assert inserted == 5

    with session_scope(factory) as session:
        frame = read_price_range(
            session, "MSFT", first_dates[0].date(), overlap_dates[-1].date()
        )

    assert len(frame) == 7
    assert frame.index.is_unique
    # Existing dates are revised on the same basis as the new dates.
    original_overlap = _bars(overlap_dates, start_value=200.0).loc[first_dates[-3:]]
    pd.testing.assert_frame_equal(
        frame.loc[first_dates[-3:]], original_overlap, check_freq=False
    )


def test_read_partial_range_returns_subset(factory):
    dates = pd.date_range("2026-01-05", periods=5, freq="B")
    bars = _bars(dates)
    with session_scope(factory) as session:
        write_price_bars(session, "GOOG", bars)

    with session_scope(factory) as session:
        frame = read_price_range(session, "GOOG", dates[1].date(), dates[3].date())

    pd.testing.assert_frame_equal(frame, bars.iloc[1:4], check_freq=False)


def test_read_range_with_no_data_returns_empty_frame_with_right_columns(factory):
    with session_scope(factory) as session:
        frame = read_price_range(session, "NOPE", date(2026, 1, 1), date(2026, 1, 31))

    assert list(frame.columns) == list(PRICE_COLUMNS)
    assert frame.empty
    assert frame.index.name == "Date"
    assert isinstance(frame.index, pd.DatetimeIndex)
    assert frame.index.unit == "ns"


def test_cached_date_range_returns_min_max_and_none_when_empty(factory):
    with session_scope(factory) as session:
        assert cached_date_range(session, "TSLA") is None

    dates = pd.date_range("2026-02-02", periods=4, freq="B")
    with session_scope(factory) as session:
        write_price_bars(session, "TSLA", _bars(dates))

    with session_scope(factory) as session:
        result = cached_date_range(session, "TSLA")

    assert result == (dates[0].date(), dates[-1].date())


def test_list_symbols_returns_registered_symbols_alphabetically(factory):
    dates = pd.date_range("2026-01-05", periods=2, freq="B")
    with session_scope(factory) as session:
        write_price_bars(session, "MSFT", _bars(dates))
        write_price_bars(session, "AAPL", _bars(dates))
        write_price_bars(session, "GOOG", _bars(dates))

    with session_scope(factory) as session:
        symbols = list_symbols(session)

    assert symbols == ["AAPL", "GOOG", "MSFT"]


def test_list_symbols_returns_empty_list_when_no_stocks_registered(factory):
    with session_scope(factory) as session:
        assert list_symbols(session) == []


def test_get_or_create_stock_is_idempotent(factory):
    with session_scope(factory) as session:
        first_id = get_or_create_stock(session, "NFLX")
    with session_scope(factory) as session:
        second_id = get_or_create_stock(session, "NFLX")

    assert first_id == second_id

    with session_scope(factory) as session:
        count = session.execute(
            select(func.count())
            .select_from(MD_STOCKS)
            .where(MD_STOCKS.c.symbol == "NFLX")
        ).scalar_one()

    assert count == 1


def test_get_or_create_stock_handles_concurrent_first_create_race(factory, monkeypatch):
    """A missed first read still resolves the winner through native ON CONFLICT."""
    from maverick.market_data import data as data_module

    with session_scope(factory) as session:
        winner_id = get_or_create_stock(session, "RACE")

    real_find_stock_id = data_module._find_stock_id
    call_count = {"n": 0}

    def fake_find_stock_id(session, symbol):
        call_count["n"] += 1
        if symbol == "RACE" and call_count["n"] == 1:
            return None
        return real_find_stock_id(session, symbol)

    monkeypatch.setattr(data_module, "_find_stock_id", fake_find_stock_id)

    with session_scope(factory) as session:
        result_id = get_or_create_stock(session, "RACE")

    assert result_id == winner_id
    assert call_count["n"] >= 2

    with session_scope(factory) as session:
        count = session.execute(
            select(func.count())
            .select_from(MD_STOCKS)
            .where(MD_STOCKS.c.symbol == "RACE")
        ).scalar_one()

    assert count == 1


def test_duplicate_input_dates_use_last_bar_and_count_once(factory):
    dates = pd.DatetimeIndex(["2026-01-05", "2026-01-05"])
    with session_scope(factory) as session:
        assert write_price_bars(session, "AAPL", _bars(dates)) == 1
    with session_scope(factory) as session:
        result = read_price_range(session, "AAPL", dates[0].date(), dates[0].date())
    assert result.Close.tolist() == [101.5]


def test_low_priced_crypto_and_fractional_volume_round_trip(factory):
    close = Decimal("0.000000012345678901")
    volume = Decimal("123.456789012345678901")
    frame = pd.DataFrame(
        {
            "Open": [close],
            "High": [close],
            "Low": [close],
            "Close": [close],
            "Volume": [volume],
        },
        index=pd.DatetimeIndex(["2026-11-01"], name="Date"),
    )
    with session_scope(factory) as session:
        write_price_bars(session, "BINANCE:SHIB/USDT", frame)
    with session_scope(factory) as session:
        result = read_price_range(
            session, "BINANCE:SHIB/USDT", date(2026, 11, 1), date(2026, 11, 1)
        )

    assert result.Close.iloc[0] == float(close)
    assert result.Volume.iloc[0] == float(volume)
    assert isinstance(result.Volume.iloc[0], float)
    for name in ("open", "high", "low", "close", "volume"):
        column_type = MD_PRICE_BARS.c[name].type
        assert isinstance(column_type, Numeric)
        assert (column_type.precision, column_type.scale) == (38, 18)
    symbol_type = MD_STOCKS.c.symbol.type
    assert isinstance(symbol_type, String)
    assert symbol_type.length == 64


def test_integral_volume_output_does_not_round_through_float():
    value = Decimal("9007199254740993")  # One greater than 2**53.
    result = _read_volume(value)
    assert result == 9_007_199_254_740_993
    assert isinstance(result, int)


def test_postgresql_legacy_daily_bar_columns_are_widened(monkeypatch):
    from maverick.market_data import data as data_module

    engine = MagicMock()
    engine.dialect.name = "postgresql"
    monkeypatch.setattr(data_module, "ensure_schema", lambda engine, metadata: False)

    class Inspector:
        def get_columns(self, table):
            if table == "md_stocks":
                return [{"name": "symbol", "type": String(20)}]
            return [
                {
                    "name": name,
                    "type": BigInteger() if name == "volume" else Numeric(12, 4),
                }
                for name in ("open", "high", "low", "close", "volume")
            ]

    monkeypatch.setattr(data_module, "inspect", lambda engine: Inspector())
    connection = engine.begin.return_value.__enter__.return_value

    assert ensure_market_data_schema(engine) is True

    statements = [call.args[0] for call in connection.exec_driver_sql.call_args_list]
    assert statements[0] == (
        "ALTER TABLE md_stocks ALTER COLUMN symbol TYPE VARCHAR(64)"
    )
    assert statements[1:] == [
        f"ALTER TABLE md_price_bars ALTER COLUMN {name} TYPE NUMERIC(38,18)"
        for name in ("open", "high", "low", "close", "volume")
    ]
