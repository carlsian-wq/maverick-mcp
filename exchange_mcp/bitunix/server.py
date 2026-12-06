"""Independent Bitunix FastMCP assembly with exactly three account tools."""

from collections.abc import Callable
from typing import Any

from fastmcp import FastMCP

from exchange_mcp.bitunix.client import BitunixClient
from exchange_mcp.common.tools import READ_ONLY_ANNOTATIONS, account_tool


def build_server(client_factory: Callable[[], BitunixClient] | None = None) -> FastMCP:
    factory = client_factory or BitunixClient
    mcp = FastMCP(name="bitunix", version="1.0.0")

    @mcp.tool(name="bitunix_get_balances", annotations=READ_ONLY_ANNOTATIONS)
    async def get_balances() -> dict[str, Any]:
        """Read the Bitunix USDT-futures account balance from Credential Manager."""
        return await account_tool("bitunix", "balances", lambda: factory().balances())

    @mcp.tool(name="bitunix_get_positions", annotations=READ_ONLY_ANNOTATIONS)
    async def get_positions(symbol: str | None = None) -> dict[str, Any]:
        """Read pending Bitunix USDT-futures positions, optionally for one symbol."""
        return await account_tool(
            "bitunix", "positions", lambda: factory().positions(symbol=symbol)
        )

    @mcp.tool(name="bitunix_get_fill_history", annotations=READ_ONLY_ANNOTATIONS)
    async def get_fill_history(
        start: str | None = None,
        end: str | None = None,
        symbol: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Read signed Bitunix USDT-futures fills, newest first.

        Use only next_cursor for the following page. Times are ISO 8601; naive
        values are interpreted as UTC. Each request reads at most 100 fills.
        """
        return await account_tool(
            "bitunix",
            "fill_history",
            lambda: factory().fills(
                start=start,
                end=end,
                symbol=symbol,
                limit=limit,
                cursor=cursor,
            ),
        )

    return mcp
