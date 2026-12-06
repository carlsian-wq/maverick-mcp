"""Direct, read-only async REST client for Hyperliquid account information."""

import asyncio
import re
from typing import Any

import httpx

from exchange_mcp.common.config import HttpSettings, hyperliquid_settings
from exchange_mcp.common.cursors import cursor_int, decode_cursor, encode_cursor
from exchange_mcp.common.errors import ExchangeError
from exchange_mcp.common.http import request_json
from exchange_mcp.common.time_ranges import TimeWindow, fill_window
from exchange_mcp.common.values import iso_from_ms
from exchange_mcp.hyperliquid import normalize

_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")
_COIN = re.compile(r"^[A-Z0-9@/_:.-]{1,40}$")
_CURSOR_KIND = "hyperliquid-fills"
_MAX_FILLS_PER_RESPONSE = 2000


def _window_from_ms(start_ms: int, end_ms: int) -> TimeWindow:
    return TimeWindow(
        start_ms=start_ms,
        end_ms=end_ms,
        start=iso_from_ms(start_ms) or "",
        end=iso_from_ms(end_ms) or "",
    )


def _fill_key(row: Any) -> tuple[int, int]:
    if not isinstance(row, dict):
        raise ExchangeError("Hyperliquid returned an invalid fill.")
    try:
        return int(row["time"]), int(row["tid"])
    except (KeyError, TypeError, ValueError):
        raise ExchangeError(
            "Hyperliquid returned a fill without a valid cursor key."
        ) from None


class HyperliquidClient:
    def __init__(
        self,
        settings: HttpSettings | None = None,
        address: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        default_settings, default_address = hyperliquid_settings()
        self.settings = settings or default_settings
        self.address = address or default_address
        self.transport = transport

    def _address(self) -> str:
        address = (self.address or "").strip()
        if not _ADDRESS.fullmatch(address):
            raise ExchangeError(
                "Set HYPERLIQUID_ADDRESS to the public 0x account address in .env. "
                "No signing key is used by this read-only server."
            )
        return address

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.settings.base_url,
            timeout=self.settings.timeout_seconds,
            headers={"Accept": "application/json"},
            transport=self.transport,
        )

    async def _info(
        self,
        http: httpx.AsyncClient,
        request_type: str,
        address: str,
        **extra: Any,
    ) -> Any:
        payload = await request_json(
            http,
            "Hyperliquid",
            "POST",
            "/info",
            json={"type": request_type, "user": address, **extra},
            retries=self.settings.retries,
        )
        if isinstance(payload, dict) and (
            "error" in payload or payload.get("status") not in (None, "ok")
        ):
            raise ExchangeError(
                f"Hyperliquid rejected the {request_type} account read."
            )
        if isinstance(payload, str):
            raise ExchangeError(
                f"Hyperliquid rejected the {request_type} account read."
            )
        return payload

    async def balances(self) -> dict[str, Any]:
        address = self._address()
        async with self._http() as http:
            perp, spot = await asyncio.gather(
                self._info(http, "clearinghouseState", address),
                self._info(http, "spotClearinghouseState", address),
            )
        if not isinstance(perp, dict):
            raise ExchangeError("Hyperliquid returned an invalid perpetual state.")
        return {
            "perpetual": {
                "margin_summary": normalize.margin_summary(perp.get("marginSummary")),
                "cross_margin_summary": normalize.margin_summary(
                    perp.get("crossMarginSummary")
                ),
                "withdrawable": normalize.decimal_text(perp.get("withdrawable")),
            },
            "spot": normalize.spot_balances(spot),
            "aggregation_note": (
                "Perpetual and spot balances are separate views; unified-account "
                "collateral can appear in spot and must not be summed twice."
            ),
        }

    async def positions(self) -> dict[str, Any]:
        address = self._address()
        async with self._http() as http:
            state = await self._info(http, "clearinghouseState", address)
        positions = normalize.perpetual_positions(state)
        return {
            "market": "perpetual",
            "count": len(positions),
            "positions": positions,
        }

    def _cursor(
        self,
        cursor: str,
    ) -> tuple[TimeWindow, str | None, tuple[int, int]]:
        payload = decode_cursor(cursor, _CURSOR_KIND)
        start_ms = cursor_int(payload, "start_ms")
        end_ms = cursor_int(payload, "end_ms", minimum=1)
        after_time = cursor_int(payload, "after_time")
        after_tid = cursor_int(payload, "after_tid")
        if start_ms >= end_ms:
            raise ExchangeError("Invalid pagination cursor time range.")
        coin = payload.get("coin")
        if coin is not None and (
            not isinstance(coin, str) or not _COIN.fullmatch(coin)
        ):
            raise ExchangeError("Invalid pagination cursor coin filter.")
        return _window_from_ms(start_ms, end_ms), coin, (after_time, after_tid)

    async def fills(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        coin: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        if isinstance(limit, bool) or not 1 <= limit <= _MAX_FILLS_PER_RESPONSE:
            raise ExchangeError("limit must be an integer between 1 and 2000.")
        after: tuple[int, int] | None = None
        if cursor:
            if start is not None or end is not None or coin is not None:
                raise ExchangeError("Pass cursor without start, end, or coin.")
            window, coin, after = self._cursor(cursor)
        else:
            window = fill_window(start, end)
        if coin is not None:
            coin = coin.strip().upper()
            if not _COIN.fullmatch(coin):
                raise ExchangeError("coin contains unsupported characters.")

        address = self._address()
        query_start = after[0] if after else window.start_ms
        async with self._http() as http:
            payload = await self._info(
                http,
                "userFillsByTime",
                address,
                startTime=query_start,
                endTime=window.end_ms,
            )
        if not isinstance(payload, list):
            raise ExchangeError("Hyperliquid returned an invalid fill history.")
        keyed = sorted((_fill_key(row), row) for row in payload)
        if after:
            keyed = [item for item in keyed if item[0] > after]
        candidates = [
            item
            for item in keyed
            if coin is None or str(item[1].get("coin") or "").upper() == coin
        ]

        # Paginate the unfiltered stream when a full page has few or no coin
        # matches: later exchange pages can still contain the requested coin.
        # The next call filters the inclusive boundary by (time, trade ID).
        if len(candidates) > limit:
            selected = candidates[:limit]
            continuation_key = selected[-1][0]
        else:
            selected = candidates
            continuation_key = keyed[-1][0] if keyed else None
        has_more = (bool(selected) and len(candidates) > limit) or (
            continuation_key is not None and len(payload) >= _MAX_FILLS_PER_RESPONSE
        )
        if has_more and after and continuation_key and continuation_key <= after:
            raise ExchangeError(
                "Hyperliquid pagination did not advance; narrow the time range."
            )
        next_cursor = (
            encode_cursor(
                _CURSOR_KIND,
                {
                    "start_ms": window.start_ms,
                    "end_ms": window.end_ms,
                    "coin": coin,
                    "after_time": continuation_key[0],
                    "after_tid": continuation_key[1],
                },
            )
            if has_more and continuation_key
            else None
        )
        return {
            "market": "perpetual_and_spot",
            "window": {"start": window.start, "end": window.end},
            "coin": coin,
            "sort_order": "time_then_trade_id_ascending",
            "count": len(selected),
            "fills": [normalize.fill(row) for _, row in selected],
            "exchange_rows": len(payload),
            "truncated": next_cursor is not None,
            "next_cursor": next_cursor,
            "history_limit": {
                "maximum_recent_fills": 10000,
                "note": (
                    "Hyperliquid makes only the 10,000 most recent fills available; "
                    "older or very large ranges can be incomplete even with cursors."
                ),
            },
        }
