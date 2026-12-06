"""Shared STDIO/HTTP bootstrap for independent exchange MCP entry points."""

import argparse
from collections.abc import Callable

from dotenv import find_dotenv, load_dotenv
from fastmcp import FastMCP


def run_server(
    name: str,
    build_server: Callable[[], FastMCP],
    default_port: int,
    argv: list[str] | None = None,
) -> None:
    parser = argparse.ArgumentParser(
        prog=f"{name}-mcp",
        description=f"Read-only {name} exchange-account MCP server.",
    )
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=default_port)
    args = parser.parse_args(argv)
    dotenv_path = find_dotenv(usecwd=True)
    if dotenv_path:
        load_dotenv(dotenv_path)
    mcp = build_server()
    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="http", host=args.host, port=args.port)
