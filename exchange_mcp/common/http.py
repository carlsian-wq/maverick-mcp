"""Bounded async HTTP retries without response-body or credential leakage."""

import asyncio
from collections.abc import Callable
from typing import Any

import httpx

from exchange_mcp.common.errors import ExchangeError

_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
Headers = dict[str, str] | Callable[[], dict[str, str]]


async def request_json(
    client: httpx.AsyncClient,
    exchange: str,
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json: dict[str, Any] | None = None,
    headers: Headers | None = None,
    retries: int = 2,
) -> Any:
    """Return decoded JSON, retrying only transient transport/status failures."""
    for attempt in range(retries + 1):
        current_headers: dict[str, str] | None = (
            headers() if callable(headers) else headers
        )
        try:
            response = await client.request(
                method,
                path,
                params=params,
                json=json,
                headers=current_headers,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            if attempt < retries:
                await asyncio.sleep(0.25 * (attempt + 1))
                continue
            raise ExchangeError(
                f"{exchange} request failed after {attempt + 1} attempts "
                f"({type(exc).__name__}). Check the network and try again."
            ) from None

        if response.status_code in _RETRY_STATUSES and attempt < retries:
            await asyncio.sleep(0.25 * (attempt + 1))
            continue
        if response.status_code != 200:
            raise ExchangeError(
                f"{exchange} returned HTTP {response.status_code}. "
                "No response body was retained."
            )
        try:
            return response.json()
        except ValueError:
            raise ExchangeError(f"{exchange} returned a non-JSON response.") from None

    raise ExchangeError(f"{exchange} request failed unexpectedly.")
