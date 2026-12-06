"""Lossless Hyperliquid account response normalization."""

from decimal import Decimal
from typing import Any

from exchange_mcp.common.errors import ExchangeError
from exchange_mcp.common.values import (
    decimal_text,
    decimal_value,
    decimal_zero,
    iso_from_ms,
)


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ExchangeError(f"Hyperliquid returned an invalid {label} response.")
    return value


def margin_summary(value: Any) -> dict[str, str]:
    raw = _mapping(value or {}, "margin summary")
    fields = {
        "accountValue": "account_value",
        "totalMarginUsed": "total_margin_used",
        "totalNtlPos": "total_notional_position",
        "totalRawUsd": "total_raw_usd",
    }
    return {target: decimal_zero(raw.get(source)) for source, target in fields.items()}


def spot_balances(value: Any) -> list[dict[str, Any]]:
    raw = _mapping(value, "spot state")
    rows = raw.get("balances") or []
    if not isinstance(rows, list):
        raise ExchangeError("Hyperliquid returned invalid spot balances.")
    result = []
    for item in rows:
        row = _mapping(item, "spot balance")
        total = decimal_value(row.get("total"))
        hold = decimal_value(row.get("hold"))
        result.append(
            {
                "coin": str(row.get("coin") or ""),
                "token": row.get("token"),
                "total": format(total, "f"),
                "hold": format(hold, "f"),
                "available": format(total - hold, "f"),
                "entry_notional": decimal_zero(row.get("entryNtl")),
            }
        )
    return sorted(result, key=lambda row: row["coin"])


def perpetual_positions(value: Any) -> list[dict[str, Any]]:
    raw = _mapping(value, "perpetual state")
    rows = raw.get("assetPositions") or []
    if not isinstance(rows, list):
        raise ExchangeError("Hyperliquid returned invalid perpetual positions.")
    result = []
    for item in rows:
        wrapper = _mapping(item, "position")
        row = _mapping(wrapper.get("position"), "position")
        signed_size = decimal_value(row.get("szi"))
        if signed_size == 0:
            continue
        leverage = _mapping(row.get("leverage") or {}, "leverage")
        funding = _mapping(row.get("cumFunding") or {}, "funding")
        leverage_value = leverage.get("value")
        result.append(
            {
                "coin": str(row.get("coin") or ""),
                "side": "long" if signed_size > 0 else "short",
                "size": format(signed_size.copy_abs(), "f"),
                "signed_size": format(signed_size, "f"),
                "entry_price": decimal_text(row.get("entryPx")),
                "position_value": decimal_text(row.get("positionValue")),
                "unrealized_pnl": decimal_text(row.get("unrealizedPnl")),
                "return_on_equity": decimal_text(row.get("returnOnEquity")),
                "liquidation_price": decimal_text(row.get("liquidationPx")),
                "margin_used": decimal_text(row.get("marginUsed")),
                "max_leverage": row.get("maxLeverage"),
                "leverage": {
                    "type": leverage.get("type"),
                    "value": leverage_value,
                    "raw_usd": decimal_text(leverage.get("rawUsd")),
                },
                "cumulative_funding": {
                    "all_time": decimal_text(funding.get("allTime")),
                    "since_open": decimal_text(funding.get("sinceOpen")),
                    "since_change": decimal_text(funding.get("sinceChange")),
                },
            }
        )
    return sorted(result, key=lambda row: row["coin"])


def fill(row: Any) -> dict[str, Any]:
    raw = _mapping(row, "fill")
    try:
        time_ms = int(raw["time"])
        trade_id = int(raw["tid"])
        order_id = int(raw["oid"])
    except (KeyError, TypeError, ValueError):
        raise ExchangeError(
            "Hyperliquid returned a fill with invalid identifiers."
        ) from None
    crossed = raw.get("crossed")
    side = {"B": "buy", "A": "sell"}.get(str(raw.get("side")), raw.get("side"))
    return {
        "trade_id": trade_id,
        "order_id": order_id,
        "time": iso_from_ms(time_ms),
        "time_ms": time_ms,
        "coin": str(raw.get("coin") or ""),
        "side": side,
        "direction": raw.get("dir"),
        "price": decimal_zero(raw.get("px")),
        "size": decimal_zero(raw.get("sz")),
        "start_position": decimal_text(raw.get("startPosition")),
        "closed_pnl": decimal_text(raw.get("closedPnl")),
        "fee": decimal_text(raw.get("fee")),
        "fee_token": raw.get("feeToken"),
        "builder_fee": decimal_text(raw.get("builderFee")),
        "liquidity": (
            "taker" if crossed is True else "maker" if crossed is False else None
        ),
        "transaction_hash": raw.get("hash"),
        "client_order_id": raw.get("cloid"),
    }


def as_decimal(value: Any) -> Decimal:
    """Expose decimal parsing for ordering code without converting to float."""
    return decimal_value(value)
