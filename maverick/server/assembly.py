"""Builds the FastMCP server: wires platform infrastructure and every domain's service and tools together. Second layer: imports every maverick.<domain> package, maverick.platform, and this package's prompts module."""

from fastmcp import FastMCP

import maverick
from maverick.backtesting import backtesting_extra_available
from maverick.backtesting import tools as backtesting_tools
from maverick.market_data import tools as market_data_tools
from maverick.market_data.config import get_intraday_settings
from maverick.market_data.crypto import CCXTFetcher
from maverick.market_data.fetchers import YFinanceFetcher, build_mover_fetcher
from maverick.market_data.service import MarketDataService
from maverick.market_data.service_intraday import IntradayMarketDataService
from maverick.platform.cache import Cache
from maverick.platform.config import get_platform_settings
from maverick.platform.db import create_engine_from_settings
from maverick.portfolio import tools as portfolio_tools
from maverick.portfolio.service import PortfolioService
from maverick.portfolio.service_journal import JournalService
from maverick.research import research_extra_available
from maverick.research import tools as research_tools
from maverick.screening import tools as screening_tools
from maverick.screening.service import ScreeningService
from maverick.server import prompts
from maverick.technical import tools as technical_tools
from maverick.technical.service import TechnicalService

_SERVER_NAME = "maverick-mcp"


def build_server() -> FastMCP:
    """Assemble every domain's service and tools onto one `FastMCP` instance.

    Assembly order is binding (see the phase 8 decision log and the server
    recon it restates):

    1. `get_platform_settings()` resolves one shared `Engine` (via
       `platform.db.create_engine_from_settings`) and one shared `Cache`.
    2. `MarketDataService` is constructed FIRST: its `__init__` eagerly
       creates its schema (every other domain's is lazy), and it needs a
       `YFinanceFetcher` plus a `MoverFetcher` built via
       `market_data.fetchers.build_mover_fetcher`. The sibling intraday
       service shares the same engine and public `CCXTFetcher`, with its own
       page size, schema, and interval-aware settings.
    3. `ScreeningService`/`PortfolioService` inject that one daily
       `MarketDataService`; `TechnicalService` also receives the sibling
       intraday service for its dedicated tool.
    4. `JournalService` is portfolio's standalone sibling service (shared
       engine, own schema); it is wired into `portfolio.tools.configure`'s
       optional `journal_service` parameter rather than composed inside
       `PortfolioService`.
    5. Daily/intraday `BacktestingService` instances and `ResearchService`
       are constructed -- and their heavy-dependency service modules imported
       -- only when their extras
       are installed (`backtesting_extra_available()`/
       `research_extra_available()`). Each domain's own `tools.register()`
       already degrades to zero tools with one warning log when its extra
       is absent, so this function never raises for a base install.
    6. Per domain: `configure(...)` then `register(mcp)`.
    """
    settings = get_platform_settings()
    engine = create_engine_from_settings(settings.database)
    cache = Cache(settings.cache, redis_settings=settings.redis)

    yf = YFinanceFetcher(http_settings=settings.http)
    intraday_settings = get_intraday_settings()
    ccxt = CCXTFetcher(
        http_settings=settings.http,
        intraday_page_limit=intraday_settings.page_limit,
    )
    movers = build_mover_fetcher(yf)
    market_data = MarketDataService(engine, cache, yf, movers, ccxt=ccxt)
    intraday_market_data = IntradayMarketDataService(
        engine, ccxt=ccxt, settings=intraday_settings
    )

    screening = ScreeningService(engine, market_data)
    portfolio = PortfolioService(engine, market_data)
    technical = TechnicalService(market_data, intraday_market_data=intraday_market_data)
    journal = JournalService(engine)

    mcp = FastMCP(name=_SERVER_NAME, version=maverick.__version__)

    market_data_tools.configure(market_data, intraday_market_data)
    market_data_tools.register(mcp)

    screening_tools.configure(screening)
    screening_tools.register(mcp)

    portfolio_tools.configure(portfolio, journal_service=journal)
    portfolio_tools.register(mcp)

    technical_tools.configure(technical)
    technical_tools.register(mcp)

    if backtesting_extra_available():
        from maverick.backtesting.service import BacktestingService
        from maverick.backtesting.service_intraday import IntradayBacktestingService

        backtesting_tools.configure(
            BacktestingService(market_data),
            IntradayBacktestingService(intraday_market_data),
        )
    backtesting_tools.register(mcp)

    if research_extra_available():
        from maverick.research.service import ResearchService

        research_tools.configure(ResearchService())
    research_tools.register(mcp)

    prompts.register(mcp)

    return mcp
