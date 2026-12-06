"""Console entry point for the standalone Hyperliquid MCP process."""

from exchange_mcp.common.app import run_server
from exchange_mcp.hyperliquid.server import build_server


def main(argv: list[str] | None = None) -> None:
    run_server("hyperliquid", build_server, default_port=8004, argv=argv)


if __name__ == "__main__":
    main()
