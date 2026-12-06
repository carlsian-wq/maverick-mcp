"""Signed GET-only async client for Bitunix USDT-futures account reads."""

import hashlib
import re
import time
import uuid
from typing import Any

import httpx

from exchange_mcp.bitunix import normalize
from exchange_mcp.common.config import HttpSettings, bitunix_settings
from exchange_mcp.common.credentials import (
    CredentialStore,
    KeyringStore,
    bitunix_credentials,
    redact,
)
from exchange_mcp.common.cursors import cursor_int, decode_cursor, encode_cursor
from exchange_mcp.common.errors import ExchangeError
from exchange_mcp.common.http import request_json
from exchange_mcp.common.time_ranges import TimeWindow, fill_window
from exchange_mcp.common.values import iso_from_ms

_ACCOUNT_PATH = "/api/v1/futures/account"
_POSITIONS_PATH = "/api/v1/futures/position/get_pending_positions"
_FILLS_PATH = "/api/v1/futures/trade/get_history_trades"
_SYMBOL = re.compile(r"^[A-Z0-9]{2,30}USDT$")
_CURSOR_KIND = "bitunix-fills"
_MAX_FILLS_PER_REQUEST = 100


def canonical_query(params: dict[str, Any]) -> str:
    # Bitunix signing deliberately concatenates sorted keys and values without
    # '&' or '='. See the official REST signature example, queryParams=id1uid200:
    # https://www.bitunix.com/api-docs/futures/common/sign.html
    def text(value: Any) -> str:
        if isinstance(value, bool):
            return str(value).lower()
        return str(value)

    return "".join(f"{key}{text(params[key])}" for key in sorted(params))


def generate_signature(
    api_key: str,
    api_secret: str,
    nonce: str,
    timestamp: str,
    query_params: str = "",
) -> str:
    digest_input = nonce + timestamp + api_key + query_params
    digest = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()
    return hashlib.sha256((digest + api_secret).encode("utf-8")).hexdigest()


def auth_headers(
    api_key: str,
    api_secret: str,
    query_params: str,
    *,
    nonce: str | None = None,
    timestamp: str | None = None,
) -> dict[str, str]:
    nonce = nonce or uuid.uuid4().hex
    timestamp = timestamp or str(int(time.time() * 1000))
    return {
        "api-key": api_key,
        "sign": generate_signature(api_key, api_secret, nonce, timestamp, query_params),
        "nonce": nonce,
        "timestamp": timestamp,
        "language": "en-US",
    }


def _window_from_ms(start_ms: int, end_ms: int) -> TimeWindow:
    return TimeWindow(
        start_ms=start_ms,
        end_ms=end_ms,
        start=iso_from_ms(start_ms) or "",
        end=iso_from_ms(end_ms) or "",
    )


def _symbol(value: str | None) -> str | None:
    if value is None:
        return None
    symbol = value.strip().upper()
    if not _SYMBOL.fullmatch(symbol):
        raise ExchangeError(
            "symbol must be a Bitunix USDT-futures pair such as BTCUSDT."
        )
    return symbol


class BitunixClient:
    def __init__(
        self,
        settings: HttpSettings | None = None,
        credential_store: CredentialStore | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or bitunix_settings()
        self.credential_store = credential_store or KeyringStore()
        self.transport = transport

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.settings.base_url,
            timeout=self.settings.timeout_seconds,
            headers={"Accept": "application/json", "Accept-Language": "en-US"},
            transport=self.transport,
        )

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        params = params or {}
        api_key, api_secret = bitunix_credentials(self.credential_store)
        query = canonical_query(params)
        async with self._http() as http:
            payload = await request_json(
                http,
                "Bitunix",
                "GET",
                path,
                params=params,
                headers=lambda: auth_headers(api_key, api_secret, query),
                retries=self.settings.retries,
            )
        if not isinstance(payload, dict):
            raise ExchangeError("Bitunix returned an invalid API envelope.")
        if payload.get("code") != 0:
            code = str(payload.get("code"))
            message = redact(
                str(payload.get("msg") or "Request rejected"), (api_key, api_secret)
            )
            raise ExchangeError(f"Bitunix API error {code}: {message}")
        return payload.get("data")

    async def balances(self) -> dict[str, Any]:
        data = await self._get(_ACCOUNT_PATH, {"marginCoin": "USDT"})
        balances = normalize.balances(data)
        return {
            "market": "usdt_futures",
            "count": len(balances),
            "balances": balances,
        }

    async def positions(self, symbol: str | None = None) -> dict[str, Any]:
        symbol = _symbol(symbol)
        params = {"symbol": symbol} if symbol else {}
        data = await self._get(_POSITIONS_PATH, params)
        positions = normalize.positions(data)
        return {
            "market": "usdt_futures",
            "symbol": symbol,
            "count": len(positions),
            "positions": positions,
        }

    def _cursor(self, cursor: str) -> tuple[TimeWindow, str | None, int]:
        payload = decode_cursor(cursor, _CURSOR_KIND)
        start_ms = cursor_int(payload, "start_ms")
        end_ms = cursor_int(payload, "end_ms", minimum=1)
        skip = cursor_int(payload, "skip")
        if start_ms >= end_ms or skip > 10_000_000:
            raise ExchangeError("Invalid pagination cursor range or offset.")
        symbol = payload.get("symbol")
        if symbol is not None and (
            not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol)
        ):
            raise ExchangeError("Invalid pagination cursor symbol.")
        return _window_from_ms(start_ms, end_ms), symbol, skip

    async def fills(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        symbol: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        if isinstance(limit, bool) or not 1 <= limit <= _MAX_FILLS_PER_REQUEST:
            raise ExchangeError("limit must be an integer between 1 and 100.")
        if cursor:
            if start is not None or end is not None or symbol is not None:
                raise ExchangeError("Pass cursor without start, end, or symbol.")
            window, symbol, skip = self._cursor(cursor)
        else:
            window = fill_window(start, end)
            symbol = _symbol(symbol)
            skip = 0
        params: dict[str, Any] = {
            "startTime": window.start_ms,
            "endTime": window.end_ms,
            "skip": skip,
            "limit": limit,
        }
        if symbol:
            params["symbol"] = symbol
        data = await self._get(_FILLS_PATH, params)
        if not isinstance(data, dict) or not isinstance(data.get("tradeList"), list):
            raise ExchangeError("Bitunix returned an invalid trade-history response.")
        rows = data["tradeList"]
        try:
            total = int(data.get("total", len(rows)))
        except (TypeError, ValueError):
            raise ExchangeError("Bitunix returned an invalid trade count.") from None
        if total < 0:
            raise ExchangeError("Bitunix returned an invalid trade count.")
        next_skip = skip + len(rows)
        has_more = bool(rows) and next_skip < total
        next_cursor = (
            encode_cursor(
                _CURSOR_KIND,
                {
                    "start_ms": window.start_ms,
                    "end_ms": window.end_ms,
                    "symbol": symbol,
                    "skip": next_skip,
                },
            )
            if has_more
            else None
        )
        return {
            "market": "usdt_futures",
            "window": {"start": window.start, "end": window.end},
            "symbol": symbol,
            "sort_order": "create_time_descending",
            "count": len(rows),
            "fills": normalize.fills(rows),
            "skip": skip,
            "limit": limit,
            "total": total,
            "truncated": next_cursor is not None,
            "next_cursor": next_cursor,
        }
