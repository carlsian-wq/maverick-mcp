"""Validated UTC windows shared by fill-history tools."""

from dataclasses import dataclass
from datetime import timedelta

from exchange_mcp.common.errors import ExchangeError
from exchange_mcp.common.values import epoch_ms, iso_timestamp, parse_datetime, utc_now


@dataclass(frozen=True)
class TimeWindow:
    start_ms: int
    end_ms: int
    start: str
    end: str


def fill_window(
    start: str | None, end: str | None, *, default_days: int = 7
) -> TimeWindow:
    end_value = parse_datetime(end, utc_now())
    start_value = parse_datetime(start, end_value - timedelta(days=default_days))
    if start_value >= end_value:
        raise ExchangeError("start must be earlier than end.")
    return TimeWindow(
        start_ms=epoch_ms(start_value),
        end_ms=epoch_ms(end_value),
        start=iso_timestamp(start_value),
        end=iso_timestamp(end_value),
    )
