"""Public crypto provider and 24/7 calendar. Third layer: no domain imports."""

import asyncio
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from typing import Any

import pandas as pd

from maverick.market_data.types import (
    INTRADAY_INTERVAL_SECONDS,
    INTRADAY_INTERVALS,
    PRICE_COLUMNS,
    IntradayInterval,
)
from maverick.platform.config import HttpSettings
from maverick.platform.http import get_breaker

_CCXT_SYMBOL = re.compile(r"^[A-Z0-9]{1,24}:[A-Z0-9]{1,24}/[A-Z0-9]{1,24}$")
_YAHOO_CRYPTO_SYMBOL = re.compile(r"^[A-Z0-9]{1,20}-(?:USDT|USDC|USD)$")
_CALENDAR_BY_SUFFIX = {
    "L": "LSE",
    "T": "JPX",
    "TO": "TSX",
    "AX": "ASX",
    "HK": "HKEX",
    "DE": "XETR",
}
_DAY_MS = 86_400_000
_CCXT_RETRIES = 2
_RETRYABLE_CCXT_ERRORS = frozenset(
    {
        "NetworkError",
        "RequestTimeout",
        "ExchangeNotAvailable",
        "OnMaintenance",
        "DDoSProtection",
        "RateLimitExceeded",
    }
)

ExchangeFactory = Callable[[str], Any]


def _retryable_ccxt_error(exc: Exception) -> bool:
    """Recognize CCXT's transient hierarchy without importing it eagerly."""
    return any(cls.__name__ in _RETRYABLE_CCXT_ERRORS for cls in type(exc).__mro__)


class CryptoCalendar:
    """Every UTC date is a daily session; there are no weekend closures."""

    tz = UTC

    def __call__(self, start: date, end: date) -> list[date]:
        days = []
        cursor = start
        while cursor <= end:
            days.append(cursor)
            cursor += timedelta(days=1)
        return days


CRYPTO_CALENDAR = CryptoCalendar()


def is_ccxt_symbol(symbol: str) -> bool:
    """Exchange-qualified input selects CCXT; validation happens before I/O."""
    return ":" in symbol


def parse_ccxt_symbol(symbol: str) -> tuple[str, str]:
    """Return ``(ccxt exchange id, unified spot pair)`` for a canonical symbol."""
    normalized = symbol.upper()
    if len(normalized) > 64 or not _CCXT_SYMBOL.fullmatch(normalized):
        raise ValueError(
            f"Invalid exchange crypto symbol {symbol!r}; use EXCHANGE:BASE/QUOTE "
            "for a spot market, for example BINANCE:BTC/USDT."
        )
    exchange, pair = normalized.split(":", 1)
    return exchange.lower(), pair


def is_yahoo_crypto_symbol(symbol: str) -> bool:
    """Recognize explicit Yahoo crypto pairs without capturing class shares."""
    return _YAHOO_CRYPTO_SYMBOL.fullmatch(symbol.upper()) is not None


def uses_utc_daily_calendar(symbol: str) -> bool:
    return is_ccxt_symbol(symbol) or is_yahoo_crypto_symbol(symbol)


def default_calendar(symbol: str) -> Any:
    """Resolve crypto's 24/7 UTC calendar or a supported equity calendar."""
    if uses_utc_daily_calendar(symbol):
        return CRYPTO_CALENDAR
    import pandas_market_calendars as mcal

    _, separator, suffix = symbol.rpartition(".")
    if not separator or suffix in {"A", "B"}:
        return mcal.get_calendar("NYSE")
    if suffix not in _CALENDAR_BY_SUFFIX:
        raise ValueError(
            f"Unsupported daily-history calendar for {symbol} (.{suffix}); "
            "a matching trading calendar is required. Quotes and fundamentals "
            "remain available."
        )
    return mcal.get_calendar(_CALENDAR_BY_SUFFIX[suffix])


def _default_exchange_factory(
    exchange_id: str, *, http_settings: HttpSettings | None = None
) -> Any:
    try:
        import ccxt
    except ImportError as exc:
        raise RuntimeError(
            "Exchange crypto data requires the optional crypto extra. "
            "Install it with `uv sync --extra crypto`."
        ) from exc
    try:
        exchange_class = getattr(ccxt, exchange_id)
    except AttributeError as exc:
        raise ValueError(f"Unknown CCXT exchange: {exchange_id}") from exc
    settings = http_settings or HttpSettings()
    # Public endpoints only: deliberately do not read or pass account credentials.
    return exchange_class(
        {
            "enableRateLimit": True,
            "timeout": max(1, int(settings.timeout_seconds * 1000)),
        }
    )


def _empty_history() -> pd.DataFrame:
    return pd.DataFrame(
        columns=list(PRICE_COLUMNS), index=pd.DatetimeIndex([], name="Date")
    )


class CCXTFetcher:
    """Lazy, injectable public spot ticker and UTC daily/intraday OHLCV provider."""

    def __init__(
        self,
        exchange_factory: ExchangeFactory | None = None,
        *,
        http_settings: HttpSettings | None = None,
        page_limit: int = 100,
        intraday_page_limit: int | None = None,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        if page_limit < 1:
            raise ValueError("CCXT page_limit must be positive")
        if intraday_page_limit is not None and intraday_page_limit < 1:
            raise ValueError("CCXT intraday_page_limit must be positive")
        if retry_backoff_seconds < 0:
            raise ValueError("CCXT retry_backoff_seconds cannot be negative")
        self._http_settings = http_settings or HttpSettings()
        self._exchange_factory = exchange_factory or partial(
            _default_exchange_factory, http_settings=self._http_settings
        )
        self._page_limit = page_limit
        self._intraday_page_limit = (
            page_limit if intraday_page_limit is None else intraday_page_limit
        )
        self._retry_backoff_seconds = retry_backoff_seconds
        self._clients: dict[str, Any] = {}

    def _client(self, exchange_id: str) -> Any:
        if exchange_id not in self._clients:
            self._clients[exchange_id] = self._exchange_factory(exchange_id)
        return self._clients[exchange_id]

    async def _call(self, exchange_id: str, method_name: str, *args: Any) -> Any:
        # Import/configuration errors stay actionable and never open the breaker.
        method = getattr(self._client(exchange_id), method_name)
        breaker = get_breaker(f"ccxt-{exchange_id}", self._http_settings)

        async def _attempt() -> Any:
            for attempt in range(_CCXT_RETRIES + 1):
                try:
                    return await asyncio.to_thread(method, *args)
                except Exception as exc:
                    if not _retryable_ccxt_error(exc) or attempt >= _CCXT_RETRIES:
                        raise
                    await asyncio.sleep(self._retry_backoff_seconds * 2**attempt)
            raise AssertionError("unreachable")

        return await breaker.call(_attempt)

    async def info(self, symbol: str) -> dict[str, Any]:
        """Map a CCXT public ticker to the fields used by the quote service."""
        exchange_id, pair = parse_ccxt_symbol(symbol)
        ticker = await self._call(exchange_id, "fetch_ticker", pair)
        last = ticker.get("last")
        if last is None:
            last = ticker.get("close")
        previous_close = ticker.get("previousClose")
        if previous_close is None:
            previous_close = ticker.get("open")
        change = ticker.get("change")
        if (
            previous_close is None
            and isinstance(last, int | float)
            and isinstance(change, int | float)
        ):
            previous_close = last - change
        return {
            "currentPrice": last,
            "previousClose": previous_close,
            "volume": ticker.get("baseVolume") or 0,
        }

    async def history(
        self, symbol: str, start: date, end: date, interval: str = "1d"
    ) -> pd.DataFrame:
        """Fetch paginated UTC daily bars in the half-open range [start, end)."""
        if interval != "1d":
            raise ValueError("CCXT history currently supports only the 1d interval")
        exchange_id, pair = parse_ccxt_symbol(symbol)
        if end <= start:
            return _empty_history()
        start_ms = int(datetime.combine(start, time.min, UTC).timestamp() * 1000)
        end_ms = int(datetime.combine(end, time.min, UTC).timestamp() * 1000)
        since = start_ms
        rows: dict[int, list[Any]] = {}

        while since < end_ms:
            batch = await self._call(
                exchange_id,
                "fetch_ohlcv",
                pair,
                "1d",
                since,
                self._page_limit,
            )
            if not batch:
                break
            for row in batch:
                timestamp = int(row[0])
                if start_ms <= timestamp < end_ms:
                    rows[timestamp] = list(row[1:6])
            next_since = max(int(row[0]) for row in batch) + _DAY_MS
            if next_since <= since:
                raise ValueError(f"CCXT pagination did not advance for {symbol}")
            if next_since >= end_ms:
                break
            since = next_since

        if not rows:
            return _empty_history()
        timestamps = sorted(rows)
        index = pd.to_datetime(timestamps, unit="ms", utc=True).tz_localize(None)
        # Normalize to midnight UTC so duplicate daily dates (e.g., off-by-one-hour
        # provider candles) collapse to a single calendar day.
        index = index.normalize()
        index.name = "Date"
        frame = pd.DataFrame(
            [rows[timestamp] for timestamp in timestamps],
            columns=list(PRICE_COLUMNS),
            index=index,
        )
        # A non-UTC-aligned provider response must not create duplicate stored dates.
        return frame[~frame.index.duplicated(keep="last")]

    async def intraday_history(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
        interval: IntradayInterval,
    ) -> pd.DataFrame:
        """Fetch aligned UTC candles in ``[start, end)`` with bounded pagination."""
        if interval not in INTRADAY_INTERVALS:
            raise ValueError(f"Unsupported CCXT intraday interval: {interval!r}")
        exchange_id, pair = parse_ccxt_symbol(symbol)
        start = (
            start.replace(tzinfo=UTC) if start.tzinfo is None else start.astimezone(UTC)
        )
        end = end.replace(tzinfo=UTC) if end.tzinfo is None else end.astimezone(UTC)
        empty = pd.DataFrame(
            columns=list(PRICE_COLUMNS),
            index=pd.DatetimeIndex([], name="Date", tz=UTC),
        )
        if end <= start:
            return empty
        start_ms, end_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
        interval_ms = INTRADAY_INTERVAL_SECONDS[interval] * 1000
        since = start_ms
        rows: dict[int, list[Any]] = {}
        while since < end_ms:
            batch = await self._call(
                exchange_id,
                "fetch_ohlcv",
                pair,
                interval,
                since,
                self._intraday_page_limit,
            )
            if not batch:
                break
            for row in batch:
                timestamp = int(row[0])
                if start_ms <= timestamp < end_ms:
                    rows[timestamp] = list(row[1:6])
            next_since = max(int(row[0]) for row in batch) + interval_ms
            if next_since <= since:
                raise ValueError(f"CCXT pagination did not advance for {symbol}")
            if next_since >= end_ms:
                break
            since = next_since
        if not rows:
            return empty
        timestamps = sorted(rows)
        index = pd.DatetimeIndex(
            pd.to_datetime(timestamps, unit="ms", utc=True), name="Date"
        ).as_unit("ns")
        return pd.DataFrame(
            [rows[timestamp] for timestamp in timestamps],
            columns=list(PRICE_COLUMNS),
            index=index,
        )
