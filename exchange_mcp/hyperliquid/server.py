"""Independent Hyperliquid FastMCP assembly with exactly three account tools."""

from collections.abc import Callable
from typing import Any

from fastmcp import FastMCP

from exchange_mcp.common.tools import READ_ONLY_ANNOTATIONS, account_tool
from exchange_mcp.hyperliquid.client import HyperliquidClient


def build_server(
    client_factory: Callable[[], HyperliquidClient] | None = None,
) -> FastMCP:
    factory = client_factory or HyperliquidClient
    mcp = FastMCP(name="hyperliquid", version="1.0.0")

    @mcp.tool(name="hyperliquid_get_balances", annotations=READ_ONLY_ANNOTATIONS)
    async def get_balances() -> dict[str, Any]:
        """Read public-address perpetual margin and spot balances without a key."""
        return await account_tool(
            "hyperliquid", "balances", lambda: factory().balances()
        )

    @mcp.tool(name="hyperliquid_get_positions", annotations=READ_ONLY_ANNOTATIONS)
    async def get_positions() -> dict[str, Any]:
        """Read open Hyperliquid perpetual positions for the configured address."""
        return await account_tool(
            "hyperliquid", "positions", lambda: factory().positions()
        )

    @mcp.tool(name="hyperliquid_get_fill_history", annotations=READ_ONLY_ANNOTATIONS)
    async def get_fill_history(
        start: str | None = None,
        end: str | None = None,
        coin: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Read perpetual and spot fills in a UTC window, oldest first.

        Use only next_cursor for the following page. Times are ISO 8601; naive
        values are interpreted as UTC. The exchange limits historical access to
        the 10,000 most recent fills and 2,000 rows per response.
        """
        return await account_tool(
            "hyperliquid",
            "fill_history",
            lambda: factory().fills(
                start=start,
                end=end,
                coin=coin,
                limit=limit,
                cursor=cursor,
            ),
        )

    return mcp
