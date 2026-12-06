"""Lossless value and timestamp helpers for exchange payloads."""

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from exchange_mcp.common.errors import ExchangeError


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso_timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def utc_now_iso() -> str:
    return iso_timestamp(utc_now())


def parse_datetime(value: str | None, default: datetime) -> datetime:
    if value is None or not value.strip():
        return default
    raw = value.strip()
    if raw.endswith(("Z", "z")):
        raw = f"{raw[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ExchangeError(f"Invalid ISO 8601 timestamp: {value!r}.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def epoch_ms(value: datetime) -> int:
    return int(value.timestamp() * 1000)


def iso_from_ms(value: Any) -> str | None:
    if value is None or value == "":
        return None
    try:
        milliseconds = int(value)
        return iso_timestamp(datetime.fromtimestamp(milliseconds / 1000, UTC))
    except (TypeError, ValueError, OSError, OverflowError) as exc:
        raise ExchangeError(
            "Exchange returned an invalid millisecond timestamp."
        ) from exc


def decimal_value(value: Any, *, default: str = "0") -> Decimal:
    candidate = default if value is None or value == "" else value
    try:
        result = Decimal(str(candidate))
    except (InvalidOperation, ValueError) as exc:
        raise ExchangeError("Exchange returned an invalid decimal value.") from exc
    if not result.is_finite():
        raise ExchangeError("Exchange returned a non-finite decimal value.")
    return result


def decimal_text(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return format(decimal_value(value), "f")


def decimal_zero(value: Any) -> str:
    return format(decimal_value(value), "f")
