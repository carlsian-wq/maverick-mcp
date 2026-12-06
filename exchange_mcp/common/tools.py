"""Consistent MCP success/error envelopes with no unexpected exception text."""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from exchange_mcp.common.errors import ExchangeError
from exchange_mcp.common.values import utc_now_iso

READ_ONLY_ANNOTATIONS = {
    "read_only_hint": True,
    "destructive_hint": False,
    "idempotent_hint": True,
    "open_world_hint": True,
}


async def account_tool(
    exchange: str,
    operation: str,
    call: Callable[[], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    try:
        payload = await call()
    except ExchangeError as exc:
        return {
            "status": "error",
            "exchange": exchange,
            "operation": operation,
            "as_of": utc_now_iso(),
            "error": str(exc),
        }
    except Exception as exc:
        logging.getLogger(__name__).error(
            "%s %s failed unexpectedly (%s)",
            exchange,
            operation,
            type(exc).__name__,
        )
        return {
            "status": "error",
            "exchange": exchange,
            "operation": operation,
            "as_of": utc_now_iso(),
            "error": (
                f"{exchange} {operation} failed unexpectedly "
                f"({type(exc).__name__}). No exception details were exposed."
            ),
        }
    return {
        "status": "success",
        "exchange": exchange,
        "operation": operation,
        "as_of": utc_now_iso(),
        **payload,
    }
