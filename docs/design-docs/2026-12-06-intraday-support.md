# Intraday Market Data, Technical Analysis, And Backtesting

**Status:** implemented and verified on 2026-12-06
**Scope:** Phase 3; public CCXT spot markets only

## Goals

Add `1m`, `5m`, `15m`, `1h`, and `4h` candles without weakening the daily
history path. Intraday data must have timestamp- and interval-aware storage,
incremental caching, bounded public-exchange pagination, technical analysis on
the selected bar frequency, and backtests with matching vectorbt frequency and
annualization.

## Product Decisions

- Intraday requires canonical CCXT spot symbols such as `BINANCE:BTC/USDT`.
  Yahoo, equities, authenticated exchange access, order placement, and
  derivative symbols are out of scope.
- Add dedicated tools rather than changing daily tool signatures:
  - `market_data_get_intraday_history`
  - `technical_get_intraday_full_analysis`
  - `backtesting_run_intraday_backtest`
- The resulting surface is 40 core tools, 13 optional backtesting tools, and 3
  optional research tools: 56 with every extra. Existing daily tool names and
  parameters remain unchanged.
- Intraday history and technical analysis default to 500 bars. Backtesting
  defaults to 1,000 bars. Explicit ISO 8601 bounds use half-open `[start, end)`
  semantics; naive inputs mean UTC, and aware inputs convert to UTC. Bounds must
  align to the selected interval. An omitted end includes the current
  provisional candle.
- Strategy and indicator periods are bar counts, not durations. Intraday
  optimization, walk-forward analysis, portfolio backtests, ML strategies, and
  batch history are not part of this phase.

## Schema

Keep `md_price_bars` daily-only. Add two tables to the same database through
independent SQLAlchemy metadata:

- `md_intraday_series`: one row per `(stock_id, interval)`, with a generation,
  refresh timestamp, and continuous half-open coverage bounds.
- `md_intraday_bars`: one row per `(series_id, bar_timestamp)`, with the same
  38-digit, 18-decimal OHLCV types as daily bars.

The series row supplies per-symbol/interval optimistic concurrency and avoids
reusing the daily generation on `md_stocks`. `ensure_schema` creates both tables
idempotently; no daily values are migrated or rewritten. Bars retain UTC
instants. SQLite's naive return values are localized to UTC on reads, while
PostgreSQL values are converted to UTC.

## Market-Data Service

`IntradayMarketDataService` is separate from `MarketDataService` and shares its
engine and `CCXTFetcher`. Its `IntradaySettings` defines the default and maximum
bar counts and provider page size.

Each successful request records a continuous coverage window. Historical ranges
inside that window need no provider call. Leading or trailing expansions fetch
only uncovered ranges. A current range refreshes only the tail after a short
interval-specific TTL, including the last cached candle so a provisional close
can be revised. Disjoint requests become the active coverage window; older bars
are retained but are not treated as proof of continuous coverage.

Provider responses are validated for supported intervals, aligned timestamps,
finite OHLCV values, unique instants, and requested bounds. Empty-trading
intervals are not fabricated. A failed refresh leaves prior bars, coverage, and
freshness unchanged. Generation checks prevent an older concurrent response
from overwriting a newer one.

## CCXT Provider

`CCXTFetcher.intraday_history()` is separate from the daily `history()` method.
It uses the CCXT timeframe directly, paginates with
`next_since = last_candle_open + interval`, removes bars outside the half-open
range, deduplicates repeated pages, and rejects non-advancing pagination.

The existing lazy import and public-only client configuration remain in force.
`enableRateLimit` supplies exchange pacing. Retryable network/rate-limit
failures receive bounded exponential backoff before the shared circuit breaker;
configuration errors and non-retryable exchange errors remain immediate and
actionable. The service caps a request at 50,000 bars by default to bound page
count, memory, and public-endpoint load.

## Technical Analysis

`TechnicalService` receives the intraday market-data service optionally. Its new
full-analysis method reuses the existing timeframe-agnostic indicators and
rubrics. It requires enough bars for the configured long SMA, uses the latest
30 bars for observed support/resistance by default, preserves low-priced asset
precision, and reports interval, bar count, and a full UTC `as_of` timestamp.

Daily analysis retains its calendar-day lookback and output behavior.

## Backtesting

`IntradayBacktestingService` reuses strategy signal generation, the pure engine,
and result analysis. It lowercases OHLCV columns exactly as the daily service
does and supports the same strategy parameter overrides as the primary daily
backtest tool.

`engine.run_backtest()` gains frequency arguments with daily defaults `D` and
`252D`. Intraday maps CCXT intervals to pandas/vectorbt frequencies (`1min`,
`5min`, `15min`, `1h`, `4h`) and uses `year_freq="365D"` for a 24/7 market.
Vectorbt divides that annual duration by the bar frequency, yielding 525,600,
105,120, 35,040, 8,760, and 2,190 bars per year respectively. Trade durations
remain elapsed calendar days, so intraday trades can have fractional-day
values. Result bounds and equity/trade timestamps retain time-of-day.

## Verification

- Offline storage round trips, coverage expansion, disjoint ranges, stale-tail
  refresh, failed-refresh preservation, and concurrent generation tests.
- Provider tests for every interval, page boundaries, duplicate pages,
  non-advancing responses, rate-limit backoff, non-retryable errors, and UTC
  output.
- Tool serialization and error-shape tests, plus exact 40/13/3 assembly checks
  and a core-wheel check without CCXT.
- Technical metadata/warmup tests and proof that daily analysis is unchanged.
- Engine tests proving pandas frequency and 365-day annualization reach
  vectorbt, plus an offline end-to-end intraday strategy backtest.
- Ruff, formatting, import contracts, `ty`, documentation catalog, full pytest,
  and credential-free public CCXT smoke calls for all five intervals.

## Deferred future extension — CoinGecko metadata

CoinGecko can be added later if we need market-wide capitalization, categories,
dominance, or trending metadata that exchange APIs do not provide. Treat it as
discovery and enrichment only: resolve assets by CoinGecko ID because tickers are
ambiguous, cache aggressively within the provider's limits, and verify listing,
liquidity, candles, funding, and open interest on the target exchange before any
analysis or backtest uses a candidate. CoinGecko must not replace venue candles,
account state, or fill truth.
