"""Lossless Bitunix USDT-futures account response normalization."""

from typing import Any

from exchange_mcp.common.errors import ExchangeError
from exchange_mcp.common.values import decimal_text, decimal_zero, iso_from_ms


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ExchangeError(f"Bitunix returned an invalid {label} response.")
    return value


def balances(data: Any) -> list[dict[str, Any]]:
    rows = data if isinstance(data, list) else [data]
    result = []
    for item in rows:
        row = _mapping(item, "account")
        margin_coin = str(row.get("marginCoin") or "").upper()
        if margin_coin != "USDT":
            continue
        result.append(
            {
                "margin_coin": margin_coin,
                "available": decimal_zero(row.get("available")),
                "frozen": decimal_zero(row.get("frozen")),
                "position_margin": decimal_zero(row.get("margin")),
                "transferable": decimal_zero(row.get("transfer")),
                "cross_unrealized_pnl": decimal_zero(row.get("crossUnrealizedPNL")),
                "isolation_unrealized_pnl": decimal_zero(
                    row.get("isolationUnrealizedPNL")
                ),
                "bonus": decimal_zero(row.get("bonus")),
                "position_mode": row.get("positionMode"),
            }
        )
    return result


def positions(data: Any) -> list[dict[str, Any]]:
    if data is None:
        return []
    if not isinstance(data, list):
        raise ExchangeError("Bitunix returned an invalid position list.")
    result = []
    for item in data:
        row = _mapping(item, "position")
        result.append(
            {
                "position_id": row.get("positionId"),
                "sub_account_id": row.get("subAccountId"),
                "symbol": row.get("symbol"),
                "side": row.get("side"),
                "quantity": decimal_zero(row.get("qty")),
                "entry_value": decimal_text(row.get("entryValue")),
                "average_open_price": decimal_text(row.get("avgOpenPrice")),
                "margin_mode": row.get("marginMode"),
                "position_mode": row.get("positionMode"),
                "leverage": row.get("leverage"),
                "margin": decimal_text(row.get("margin")),
                "margin_rate": decimal_text(row.get("marginRate")),
                "unrealized_pnl": decimal_text(row.get("unrealizedPNL")),
                "realized_pnl": decimal_text(row.get("realizedPNL")),
                "liquidation_price": decimal_text(row.get("liqPrice")),
                "fees": decimal_text(row.get("fee")),
                "funding": decimal_text(row.get("funding")),
                "created_at": iso_from_ms(row.get("ctime")),
                "updated_at": iso_from_ms(row.get("mtime")),
            }
        )
    return result


def fills(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        raise ExchangeError("Bitunix returned an invalid trade list.")
    result = []
    for item in data:
        row = _mapping(item, "trade")
        result.append(
            {
                "trade_id": row.get("tradeId"),
                "order_id": row.get("orderId"),
                "position_id": row.get("positionId"),
                "client_order_id": row.get("clientId"),
                "symbol": row.get("symbol"),
                "side": row.get("side"),
                "quantity": decimal_zero(row.get("qty")),
                "price": decimal_zero(row.get("price")),
                "order_type": row.get("orderType") or row.get("type"),
                "time_in_force": row.get("effect"),
                "reduce_only": row.get("reduceOnly"),
                "margin_mode": row.get("marginMode"),
                "position_mode": row.get("positionMode"),
                "leverage": row.get("leverage"),
                "fee": decimal_text(row.get("fee")),
                "realized_pnl": decimal_text(row.get("realizedPNL")),
                "liquidity": row.get("roleType"),
                "created_at": iso_from_ms(row.get("ctime")),
                "created_at_ms": row.get("ctime"),
            }
        )
    return result
