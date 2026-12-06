"""Tests for maverick.server.assembly.build_server().

Uses an in-memory `fastmcp.Client` against the real `build_server()` --
`tests/server/conftest.py` points `DATABASE_URL` at an isolated tmp SQLite
file so the real services (each of which creates its own schema against the
one shared engine) work without touching a real deployment's database. The
dev environment has both the `[backtesting]` and `[research]` extras
installed, so the "extras present" assertions run for real here; the
"zero-extra degradation" test simulates their absence by monkeypatching
each domain's own probe function directly (mirrors
`tests/backtesting/test_tools_availability.py`/
`tests/research/test_tools_availability.py`), rather than uninstalling
anything.
"""

import pandas as pd
import pytest
from fastmcp import Client

import maverick
from maverick.backtesting import backtesting_extra_available
from maverick.backtesting import tools as backtesting_tools
from maverick.market_data.crypto import CCXTFetcher
from maverick.research import research_extra_available
from maverick.research import tools as research_tools
from maverick.server import assembly, prompts
from maverick.server.assembly import build_server

CORE_TOOL_NAMES = frozenset(
    {
        # market_data (8)
        "market_data_get_price_history",
        "market_data_get_intraday_history",
        "market_data_get_price_history_batch",
        "market_data_get_quote",
        "market_data_get_stock_fundamentals",
        "market_data_get_market_overview",
        "market_data_get_chart_links",
        "market_data_clear_market_cache",
        # screening (6)
        "screening_get_bullish",
        "screening_get_bearish",
        "screening_get_supply_demand",
        "screening_get_all",
        "screening_get_by_criteria",
        "screening_run_screens",
        # portfolio (21)
        "portfolio_add_position",
        "portfolio_get_my_portfolio",
        "portfolio_remove_position",
        "portfolio_clear_portfolio",
        "portfolio_risk_adjusted_analysis",
        "portfolio_compare_tickers",
        "portfolio_correlation_analysis",
        "portfolio_get_risk_dashboard",
        "portfolio_check_position_risk",
        "portfolio_get_regime_adjusted_sizing",
        "portfolio_get_risk_alerts",
        "portfolio_watchlist_create",
        "portfolio_watchlist_add",
        "portfolio_watchlist_remove",
        "portfolio_watchlist_brief",
        "portfolio_watchlist_list",
        "portfolio_journal_add_trade",
        "portfolio_journal_close_trade",
        "portfolio_journal_list_trades",
        "portfolio_journal_review",
        "portfolio_get_strategy_performance",
        # technical (5)
        "technical_get_rsi_analysis",
        "technical_get_macd_analysis",
        "technical_get_support_resistance",
        "technical_get_full_technical_analysis",
        "technical_get_intraday_full_analysis",
    }
)

BACKTESTING_TOOL_NAMES = frozenset(
    {
        "backtesting_run_backtest",
        "backtesting_run_intraday_backtest",
        "backtesting_optimize_strategy",
        "backtesting_walk_forward_analysis",
        "backtesting_monte_carlo_simulation",
        "backtesting_compare_strategies",
        "backtesting_list_strategies",
        "backtesting_backtest_portfolio",
        "backtesting_run_ml_strategy_backtest",
        "backtesting_train_ml_predictor",
        "backtesting_analyze_market_regimes",
        "backtesting_create_strategy_ensemble",
        "backtesting_parse_strategy",
    }
)

RESEARCH_TOOL_NAMES = frozenset(
    {
        "research_run_comprehensive",
        "research_analyze_company",
        "research_analyze_sentiment",
    }
)

assert len(CORE_TOOL_NAMES) == 40
assert len(BACKTESTING_TOOL_NAMES) == 13
assert len(RESEARCH_TOOL_NAMES) == 3
assert len(CORE_TOOL_NAMES | BACKTESTING_TOOL_NAMES | RESEARCH_TOOL_NAMES) == 56


async def _tool_names(mcp) -> set[str]:
    async with Client(mcp) as client:
        tools = await client.list_tools()
    return {tool.name for tool in tools}


async def _prompt_names(mcp) -> set[str]:
    async with Client(mcp) as client:
        result = await client.list_prompts()
    return {p.name for p in result}


async def test_server_reports_the_package_version():
    async with Client(build_server()) as client:
        server_info = client.server_info
    assert server_info.name == "maverick-mcp"
    assert server_info.version == maverick.__version__


class TestCoreToolSurface:
    """The full core tool list registers by exact name, regardless of extras."""

    async def test_core_tools_are_exactly_present(self):
        mcp = build_server()
        names = await _tool_names(mcp)
        assert CORE_TOOL_NAMES <= names

    async def test_backtesting_tools_present_when_extra_available(self):
        if not backtesting_extra_available():
            pytest.skip("[backtesting] extra not installed")
        mcp = build_server()
        names = await _tool_names(mcp)
        assert BACKTESTING_TOOL_NAMES <= names

    async def test_research_tools_present_when_extra_available(self):
        if not research_extra_available():
            pytest.skip("[research] extra not installed")
        mcp = build_server()
        names = await _tool_names(mcp)
        assert RESEARCH_TOOL_NAMES <= names

    async def test_total_tool_count_matches_installed_extras(self):
        mcp = build_server()
        names = await _tool_names(mcp)
        expected = set(CORE_TOOL_NAMES)
        if backtesting_extra_available():
            expected |= BACKTESTING_TOOL_NAMES
        if research_extra_available():
            expected |= RESEARCH_TOOL_NAMES
        assert names == expected

    async def test_prompts_registered(self):
        mcp = build_server()
        names = await _prompt_names(mcp)
        expected = {"analyze_stock", "review_portfolio"}
        if backtesting_extra_available():
            expected.add("run_backtest_workflow")
        assert names == expected


class TestZeroExtraDegradation:
    """A base install (neither extra) boots with only the 40 core tools and
    2 prompts, and never raises -- simulated by monkeypatching every copy of
    each domain's own availability probe that assembly/tools/prompts call
    (assembly.py's own imported name gates service construction; each
    `tools.py`'s private alias gates `register()`; `prompts.py`'s private
    alias gates the third prompt)."""

    @pytest.fixture(autouse=True)
    def _no_extras(self, monkeypatch):
        monkeypatch.setattr(assembly, "backtesting_extra_available", lambda: False)
        monkeypatch.setattr(assembly, "research_extra_available", lambda: False)
        monkeypatch.setattr(
            backtesting_tools, "_backtesting_extra_available", lambda: False
        )
        monkeypatch.setattr(research_tools, "_research_extra_available", lambda: False)
        monkeypatch.setattr(prompts, "_backtesting_extra_available", lambda: False)

    async def test_build_server_does_not_raise(self):
        build_server()

    async def test_only_core_tools_registered(self):
        mcp = build_server()
        names = await _tool_names(mcp)
        assert names == CORE_TOOL_NAMES

    async def test_only_two_prompts_registered(self):
        mcp = build_server()
        names = await _prompt_names(mcp)
        assert names == {"analyze_stock", "review_portfolio"}


class TestSmokeRoundTrip:
    """One cheap, network-free read tool actually round-trips through the
    real assembled server -- `market_data_get_chart_links` builds static
    URLs from its `ticker` argument with no service/DB/network call, so it
    needs no stubbing."""

    async def test_get_chart_links_round_trip(self):
        mcp = build_server()
        async with Client(mcp) as client:
            result = await client.call_tool(
                "market_data_get_chart_links", {"ticker": "AAPL"}
            )
        payload = result.data
        assert payload["status"] == "success"
        assert payload["ticker"] == "AAPL"
        assert "trading_view" in payload["charts"]


async def test_intraday_tools_round_trip_through_real_assembly(monkeypatch):
    """All three tools use the same assembled provider and cached UTC bars."""
    calls = []

    async def history(self, symbol, start, end, interval):
        calls.append((symbol, start, end, interval))
        index = pd.date_range(start, end, freq="1h", inclusive="left", name="Date")
        close = [100.0 + i * 0.01 + (i % 17) * 0.25 for i in range(len(index))]
        return pd.DataFrame(
            {
                "Open": close,
                "High": [value + 1 for value in close],
                "Low": [value - 1 for value in close],
                "Close": close,
                "Volume": [12.5] * len(index),
            },
            index=index,
        )

    monkeypatch.setattr(CCXTFetcher, "intraday_history", history)
    async with Client(build_server()) as client:
        market = await client.call_tool(
            "market_data_get_intraday_history",
            {"ticker": "BINANCE:BTC/USDT", "interval": "1h", "bars": 220},
        )
        technical = await client.call_tool(
            "technical_get_intraday_full_analysis",
            {"ticker": "BINANCE:BTC/USDT", "interval": "1h", "bars": 220},
        )
        backtest = None
        if backtesting_extra_available():
            backtest = await client.call_tool(
                "backtesting_run_intraday_backtest",
                {
                    "symbol": "BINANCE:BTC/USDT",
                    "interval": "1h",
                    "bars": 220,
                    "fast_period": 2,
                    "slow_period": 3,
                },
            )

    assert market.data["status"] == "success"
    assert market.data["record_count"] == 220
    assert market.data["index"][0].endswith("Z")
    assert technical.data["status"] == "success"
    assert technical.data["analysis_metadata"]["interval"] == "1h"
    assert technical.data["analysis_metadata"]["bars_analyzed"] == 220
    assert "+00:00" in technical.data["analysis_metadata"]["as_of"]
    if backtest is not None:
        assert backtest.data["status"] == "success"
        assert backtest.data["interval"] == "1h"
        assert backtest.data["bar_frequency"] == "1h"
        assert backtest.data["annualization"] == "365D"
        assert "T" in backtest.data["start_date"]
    assert len(calls) == 1


async def test_tool_annotations_serialize_camel_case_on_the_wire():
    """Annotations are declared with SDK v2 snake_case field names; the MCP wire
    format is camelCase. Pin both sides so a future rename cannot drop the hint."""
    mcp = build_server()
    async with Client(mcp) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    tool = tools["market_data_get_chart_links"]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    wire = tool.annotations.model_dump(by_alias=True, exclude_none=True)
    assert wire["readOnlyHint"] is True
