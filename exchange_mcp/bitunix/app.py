"""Console entry point for the standalone Bitunix MCP process."""

from exchange_mcp.bitunix.server import build_server
from exchange_mcp.common.app import run_server


def main(argv: list[str] | None = None) -> None:
    run_server("bitunix", build_server, default_port=8005, argv=argv)


if __name__ == "__main__":
    main()
