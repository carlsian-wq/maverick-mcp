from exchange_mcp.bitunix.server import build_server as build_bitunix
from exchange_mcp.hyperliquid.server import build_server as build_hyperliquid


async def test_hyperliquid_real_assembly_has_exact_read_only_surface():
    server = build_hyperliquid()
    tools = await server.list_tools()
    assert {tool.name for tool in tools} == {
        "hyperliquid_get_balances",
        "hyperliquid_get_positions",
        "hyperliquid_get_fill_history",
    }
    assert len(tools) == 3
    for tool in tools:
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False


async def test_bitunix_real_assembly_has_exact_read_only_surface():
    server = build_bitunix()
    tools = await server.list_tools()
    assert {tool.name for tool in tools} == {
        "bitunix_get_balances",
        "bitunix_get_positions",
        "bitunix_get_fill_history",
    }
    assert len(tools) == 3
    for tool in tools:
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False


def test_server_names_are_independent():
    assert build_hyperliquid().name == "hyperliquid"
    assert build_bitunix().name == "bitunix"
