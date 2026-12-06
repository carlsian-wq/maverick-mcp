"""Timestamp-aware public crypto candle storage. Third layer: data and types."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast

import pandas as pd
from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    UniqueConstraint,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from maverick.market_data.types import (
    PRICE_COLUMNS,
    IntradayInterval,
    IntradayRefresh,
    IntradaySeriesState,
)

METADATA = MetaData()
# A minimal mirror joins the shared symbol table without importing daily storage.
# Daily schema creation always runs before this independent metadata is created.
MD_STOCKS = Table(
    "md_stocks",
    METADATA,
    Column("id", Integer, primary_key=True),
    Column("symbol", String(64), nullable=False, unique=True),
)

MD_INTRADAY_SERIES = Table(
    "md_intraday_series",
    METADATA,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("stock_id", Integer, ForeignKey("md_stocks.id"), nullable=False),
    Column("interval", String(4), nullable=False),
    Column("generation", Integer, nullable=False, default=0),
    Column("refreshed_at", DateTime(timezone=True), nullable=True),
    Column("coverage_start", DateTime(timezone=True), nullable=True),
    Column("coverage_end", DateTime(timezone=True), nullable=True),
    UniqueConstraint("stock_id", "interval", name="md_intraday_series_unique"),
)

MD_INTRADAY_BARS = Table(
    "md_intraday_bars",
    METADATA,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("series_id", Integer, ForeignKey("md_intraday_series.id"), nullable=False),
    Column("bar_timestamp", DateTime(timezone=True), nullable=False),
    Column("open", Numeric(38, 18), nullable=False),
    Column("high", Numeric(38, 18), nullable=False),
    Column("low", Numeric(38, 18), nullable=False),
    Column("close", Numeric(38, 18), nullable=False),
    Column("volume", Numeric(38, 18), nullable=False),
    UniqueConstraint("series_id", "bar_timestamp", name="md_intraday_bars_unique"),
)


def _utc(value: Any) -> datetime:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize(UTC)
    else:
        timestamp = timestamp.tz_convert(UTC)
    return cast(datetime, timestamp.to_pydatetime())


def _stored(value: Any, dialect: str) -> datetime:
    timestamp = _utc(value)
    return timestamp.replace(tzinfo=None) if dialect == "sqlite" else timestamp


def _read_volume(value: Any) -> int | float:
    number = Decimal(str(value))
    if number.is_finite() and number == number.to_integral_value():
        return int(number)
    return float(number)


def _empty_frame() -> pd.DataFrame:
    index = pd.DatetimeIndex([], name="Date", tz=UTC).as_unit("ns")
    return pd.DataFrame(
        {
            name: pd.Series(dtype="int64" if name == "Volume" else "float64")
            for name in PRICE_COLUMNS
        },
        index=index,
    )


def _find_stock_id(session: Session, symbol: str) -> int | None:
    return session.execute(
        select(MD_STOCKS.c.id).where(MD_STOCKS.c.symbol == symbol)
    ).scalar_one_or_none()


def _get_or_create_stock(session: Session, symbol: str) -> int:
    stock_id = _find_stock_id(session, symbol)
    if stock_id is not None:
        return stock_id
    dialect = session.get_bind().dialect.name
    if dialect in ("sqlite", "postgresql"):
        statement = (sqlite_insert if dialect == "sqlite" else pg_insert)(MD_STOCKS)
        session.execute(
            statement.values(symbol=symbol).on_conflict_do_nothing(
                index_elements=[MD_STOCKS.c.symbol]
            )
        )
    else:
        try:
            with session.begin_nested():
                session.execute(insert(MD_STOCKS).values(symbol=symbol))
        except IntegrityError:
            if _find_stock_id(session, symbol) is None:
                raise
    stock_id = _find_stock_id(session, symbol)
    if stock_id is None:
        raise RuntimeError(f"Failed to create or find symbol {symbol!r}")
    return stock_id


def _series_id(session: Session, symbol: str, interval: IntradayInterval) -> int | None:
    return session.execute(
        select(MD_INTRADAY_SERIES.c.id)
        .join(MD_STOCKS, MD_STOCKS.c.id == MD_INTRADAY_SERIES.c.stock_id)
        .where(MD_STOCKS.c.symbol == symbol, MD_INTRADAY_SERIES.c.interval == interval)
    ).scalar_one_or_none()


def _get_or_create_series(
    session: Session, symbol: str, interval: IntradayInterval
) -> int:
    series_id = _series_id(session, symbol, interval)
    if series_id is not None:
        return series_id
    stock_id = _get_or_create_stock(session, symbol)
    dialect = session.get_bind().dialect.name
    values = {"stock_id": stock_id, "interval": interval, "generation": 0}
    if dialect in ("sqlite", "postgresql"):
        statement = (sqlite_insert if dialect == "sqlite" else pg_insert)(
            MD_INTRADAY_SERIES
        )
        session.execute(
            statement.values(**values).on_conflict_do_nothing(
                index_elements=[
                    MD_INTRADAY_SERIES.c.stock_id,
                    MD_INTRADAY_SERIES.c.interval,
                ]
            )
        )
    else:
        try:
            with session.begin_nested():
                session.execute(insert(MD_INTRADAY_SERIES).values(**values))
        except IntegrityError:
            if _series_id(session, symbol, interval) is None:
                raise
    series_id = _series_id(session, symbol, interval)
    if series_id is None:
        raise RuntimeError(f"Failed to create intraday series for {symbol} {interval}")
    return series_id


def lock_intraday_state(
    session: Session, symbol: str, interval: IntradayInterval
) -> IntradaySeriesState:
    """Create and lock one symbol/interval series in the caller's transaction."""
    series_id = _get_or_create_series(session, symbol, interval)
    row = session.execute(
        select(
            MD_INTRADAY_SERIES.c.generation,
            MD_INTRADAY_SERIES.c.refreshed_at,
            MD_INTRADAY_SERIES.c.coverage_start,
            MD_INTRADAY_SERIES.c.coverage_end,
        )
        .where(MD_INTRADAY_SERIES.c.id == series_id)
        .with_for_update()
    ).one()
    return IntradaySeriesState(
        series_id,
        row.generation,
        _utc(row.refreshed_at) if row.refreshed_at is not None else None,
        _utc(row.coverage_start) if row.coverage_start is not None else None,
        _utc(row.coverage_end) if row.coverage_end is not None else None,
    )


def reserve_intraday_generation(session: Session, series_id: int) -> int:
    return session.execute(
        update(MD_INTRADAY_SERIES)
        .where(MD_INTRADAY_SERIES.c.id == series_id)
        .values(generation=MD_INTRADAY_SERIES.c.generation + 1)
        .returning(MD_INTRADAY_SERIES.c.generation)
    ).scalar_one()


def read_intraday_range(
    session: Session,
    symbol: str,
    interval: IntradayInterval,
    start: datetime,
    end: datetime,
) -> pd.DataFrame:
    """Read UTC candles in the half-open range ``[start, end)``."""
    series_id = _series_id(session, symbol, interval)
    if series_id is None:
        return _empty_frame()
    dialect = session.get_bind().dialect.name
    rows = session.execute(
        select(
            MD_INTRADAY_BARS.c.bar_timestamp,
            MD_INTRADAY_BARS.c.open,
            MD_INTRADAY_BARS.c.high,
            MD_INTRADAY_BARS.c.low,
            MD_INTRADAY_BARS.c.close,
            MD_INTRADAY_BARS.c.volume,
        )
        .where(
            MD_INTRADAY_BARS.c.series_id == series_id,
            MD_INTRADAY_BARS.c.bar_timestamp >= _stored(start, dialect),
            MD_INTRADAY_BARS.c.bar_timestamp < _stored(end, dialect),
        )
        .order_by(MD_INTRADAY_BARS.c.bar_timestamp)
    ).all()
    if not rows:
        return _empty_frame()
    index = pd.DatetimeIndex(
        [_utc(row.bar_timestamp) for row in rows], name="Date"
    ).as_unit("ns")
    return pd.DataFrame(
        {
            "Open": [float(row.open) for row in rows],
            "High": [float(row.high) for row in rows],
            "Low": [float(row.low) for row in rows],
            "Close": [float(row.close) for row in rows],
            "Volume": [_read_volume(row.volume) for row in rows],
        },
        index=index,
    )


def write_intraday_bars(session: Session, series_id: int, frame: pd.DataFrame) -> int:
    """Upsert distinct candles using Decimal values for Numeric columns."""
    if frame.empty:
        return 0
    dialect = session.get_bind().dialect.name
    rows: dict[datetime, dict[str, Any]] = {}
    for timestamp, row in frame.iterrows():
        bar_timestamp = _utc(cast(pd.Timestamp, timestamp))
        rows[bar_timestamp] = {
            "series_id": series_id,
            "bar_timestamp": _stored(bar_timestamp, dialect),
            **{name.lower(): Decimal(str(row[name])) for name in PRICE_COLUMNS[:-1]},
            "volume": Decimal(str(row["Volume"])),
        }
    if dialect not in ("sqlite", "postgresql"):
        raise ValueError("Intraday storage requires SQLite or PostgreSQL")
    statement = (sqlite_insert if dialect == "sqlite" else pg_insert)(MD_INTRADAY_BARS)
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[
                MD_INTRADAY_BARS.c.series_id,
                MD_INTRADAY_BARS.c.bar_timestamp,
            ],
            set_={
                name.lower(): statement.excluded[name.lower()] for name in PRICE_COLUMNS
            },
        ),
        [rows[timestamp] for timestamp in sorted(rows)],
    )
    return len(rows)


def commit_intraday_snapshot(
    session: Session,
    refresh: IntradayRefresh,
    frame: pd.DataFrame,
    refreshed_at: datetime,
) -> bool:
    """Accept bars and coverage only for the latest reserved generation."""
    dialect = session.get_bind().dialect.name
    accepted = session.execute(
        update(MD_INTRADAY_SERIES)
        .where(
            MD_INTRADAY_SERIES.c.id == refresh.series_id,
            MD_INTRADAY_SERIES.c.generation == refresh.generation,
        )
        .values(
            refreshed_at=_stored(refreshed_at, dialect),
            coverage_start=_stored(refresh.coverage_start, dialect),
            coverage_end=_stored(refresh.coverage_end, dialect),
        )
        .returning(MD_INTRADAY_SERIES.c.id)
    ).scalar_one_or_none()
    if accepted is None:
        return False
    write_intraday_bars(session, refresh.series_id, frame)
    return True


def cached_intraday_range(
    session: Session, symbol: str, interval: IntradayInterval
) -> tuple[datetime, datetime] | None:
    series_id = _series_id(session, symbol, interval)
    if series_id is None:
        return None
    first, last = session.execute(
        select(
            func.min(MD_INTRADAY_BARS.c.bar_timestamp),
            func.max(MD_INTRADAY_BARS.c.bar_timestamp),
        ).where(MD_INTRADAY_BARS.c.series_id == series_id)
    ).one()
    if first is None or last is None:
        return None
    return _utc(first), _utc(last)
