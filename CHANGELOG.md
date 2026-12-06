# Changelog

## 2026-12-06 — Recorded deferred CoinGecko metadata extension

**Project:** `maverick-mcp`
**When:** 2026-12-06 15:36 PST
**Summary:** The public CCXT intraday design now records CoinGecko as a deferred future metadata extension for market-wide capitalization, categories, dominance, and trending discovery that exchange APIs do not provide.

**Details:**
- Added a deferred-extension section to `docs/design-docs/2026-12-06-intraday-support.md` and a matching one-line tracker entry in `docs/exec-plans/tech-debt-tracker.md`, so the idea survives chat context and is visible to future agents working from the repo docs.
- The trigger is specific: add CoinGecko only when crypto universe discovery or ranking needs global metadata. Use it for discovery/enrichment by CoinGecko ID, cache aggressively within provider limits, and verify listing, liquidity, candles, funding, and open interest on the target exchange before analysis or backtesting.
- No code, tool, dependency, API key, or endpoint was added. CCXT spot candles remain the current MaverickMCP crypto tape, and account/fill truth remains with the exchange account servers and bot journals.

**Verify / operate:**
- Search the repo for `CoinGecko` and confirm the design-doc section plus tech-debt tracker row.
- Nothing to restart. Revisit only when a concrete crypto-enhancement task needs market-wide metadata.

**Files:** `docs/design-docs/2026-12-06-intraday-support.md`, `docs/exec-plans/tech-debt-tracker.md`, `CHANGELOG.md`

## 2026-12-06 — Grok Build uses the read-only exchange account servers

**Project:** `maverick-mcp`
**When:** 2026-12-06 13:05 PST
**Summary:** Grok Build on this host now launches the read-only `hyperliquid` and `bitunix` MCP servers from the local checkout. The 56-tool `maverick-mcp` server stays on OpenCode and is not the closed-trade tape.

**Details:**
- Added `[mcp_servers.hyperliquid]` and `[mcp_servers.bitunix]` to `%USERPROFILE%\.grok\config.toml`. Both use the absolute `uv.exe` with `run --no-sync --directory` pointed at this checkout, `cwd` set to the same directory, and `startup_timeout_sec` 120. `cwd` is what lets `hyperliquid-mcp` load `HYPERLIQUID_ADDRESS` from this repo's `.env`. Bitunix still reads `MaverickMCP.Bitunix` from Windows Credential Manager. No address or API secret was written into the Grok config.
- Documented that launch in `docs/runbooks/mcp-clients.md`, including the Grok tool-name prefix and the reason a new Grok session is required before the tools appear. The client glance table now lists Grok Build.
- Closed-trade epochs stay on `hyperliquid-bot` `data/trade_journal.json`, the Hyperliquid 1-minute archive, and TradingView `HYPERLIQUID:*USDC.P`. These two servers are for live fill, position, and balance cross-checks. Public CCXT spot candles, stock screens, the local portfolio journal, and VectorBT backtests were left unregistered in Grok so a review does not treat them as the scalper or swing book.
- `scripts/configure_exchange_credentials.py --check` passed without printing values.

**Verify / operate:**
- `grok mcp doctor hyperliquid` and `grok mcp doctor bitunix` should report a healthy handshake.
- `grok mcp list-tools hyperliquid` should show `hyperliquid_get_balances`, `hyperliquid_get_positions`, and `hyperliquid_get_fill_history`. Bitunix should show the three `bitunix_get_*` tools.
- A Grok session started before this config change does not see the tools until a new session. Do not restart `live_engine`, `swing_engine`, macro, or the dashboard for this.

**Files:** `%USERPROFILE%\.grok\config.toml` (outside this repo), `docs/runbooks/mcp-clients.md`, `CHANGELOG.md`.

## 2026-12-06 — Added independent read-only exchange account MCP servers

**Project:** `maverick-mcp`
**When:** 2026-12-06 12:05 PST
**Summary:** Phase 4 adds two independent MCP servers (`hyperliquid` and `bitunix`) for read-only exchange account balances, positions, and fill history, alongside the existing 56-tool `maverick-mcp` server.

**Details:**
- Added `exchange_mcp/` package with shared `common/` helpers (REST client, normalizers, Windows Credential Manager via `keyring`, pagination cursors, tool annotations) and independent `hyperliquid/` and `bitunix/` sub-packages, each with their own FastMCP server, client, and CLI entry point.
- Hyperliquid server (`hyperliquid-mcp`) exposes `hyperliquid_get_balances`, `hyperliquid_get_positions`, and `hyperliquid_get_fill_history`. Uses only the public 0x account address (`HYPERLIQUID_ADDRESS`); no private key is read, stored, or required. Covers perpetual and spot balances, open perpetual positions, and perpetual + spot fill history with cursor pagination.
- Bitunix server (`bitunix-mcp`) exposes `bitunix_get_balances`, `bitunix_get_positions`, and `bitunix_get_fill_history`. Uses HMAC-SHA256 signed requests for USDT-futures reads. Credentials stored in Windows Credential Manager via `keyring` (`MaverickMCP.Bitunix` / `api-key` and `api-secret`), never in `.env` or printed.
- All monetary values returned as decimal strings (never lossy floats). Timestamps are UTC ISO 8601. Pagination uses opaque continuation cursors. Both fill-history tools freeze the end timestamp on the first call to prevent pagination drift.
- No order placement, cancellation, transfers, or withdrawals are implemented. All tools declare `readOnlyHint: true` and `destructiveHint: false`. Structural tests enforce read-only endpoint allowlists and HTTP method restrictions.
- Added `scripts/configure_exchange_credentials.py` for selective, non-printing credential import from a source `.env` file into Windows Credential Manager and the local `.env` (public Hyperliquid address only).
- Registered all three servers in global OpenCode config (`opencode.jsonc`). All six account tools verified live: Hyperliquid returned balances and fills, Bitunix signed reads succeeded with zero fills in tested windows. Real Hyperliquid cursor round-trip returned no duplicates.
- The `maverick-mcp` 56-tool inventory (40 core + 13 backtesting + 3 research) is unchanged.
- 33 focused offline tests for the exchange MCP package, all passing.

**Verify / operate:**
- Ruff lint and format pass. All 14 import-linter contracts kept. Documentation catalog check passes (67 docs). `uv lock --check` passes.
- Full suite: 1,924 passed, 6 skipped, 12 failed (same pre-existing Windows/POSIX portability issues), 14 deselected. +28 new passing tests (24 exchange MCP + 3 assembly + 1 structural).
- `ty` reports the same pre-existing Windows-only diagnostics (`SIGUSR1`, `faulthandler.register`, `os.fchmod`, `pandas_ta` imports) plus minor type-strictness warnings in test files.
- Run `python -m uv sync --extra dev --extra backtesting --extra research --extra crypto` to install all dependencies including `keyring`.
- Run `uv run python scripts/configure_exchange_credentials.py --apply` to import Bitunix credentials and set the public Hyperliquid address.
- Run `opencode mcp list` and expect `maverick-mcp`, `hyperliquid`, and `bitunix` all connected (56, 3, and 3 tools respectively). All three verified connected on 2026-12-06.
- If `uv sync` hits Windows error 32, stop only the affected MCP launch trees (uv.exe / maverick-mcp.exe / hyperliquid-mcp.exe / bitunix-mcp.exe parent-child pairs), not trading processes or OpenCode itself.

**Files:** `exchange_mcp/`, `scripts/configure_exchange_credentials.py`, `tests/exchange_mcp/`, `tests/server/test_exchange_assembly.py`, `tests/structure/test_exchange_mcp.py`, `pyproject.toml`, `.env.example`, `README.md`, `ARCHITECTURE.md`, `AGENTS.md`, `docs/runbooks/exchange-accounts.md`, `docs/runbooks/mcp-clients.md`, `docs/INDEX.md`, `docs/CATALOG.md`, `docs/testing/README.md`, `CHANGELOG.md`.

## 2026-12-06 — Added public CCXT intraday history, analysis, and backtesting

**Project:** `maverick-mcp`
**When:** 2026-12-06 06:08 PST
**Summary:** Phase 3 adds interval-aware public spot candles, full technical analysis, and rule-based backtests through three dedicated MCP tools while preserving every daily tool signature and daily storage behavior. The complete server now exposes 40 core, 13 backtesting, and 3 research tools, for 56 total.

**Details:**
- Added `market_data_get_intraday_history`, `technical_get_intraday_full_analysis`, and `backtesting_run_intraday_backtest` for canonical public CCXT spot symbols such as `BINANCE:BTC/USDT`. Supported intervals are `1m`, `5m`, `15m`, `1h`, and `4h`; ISO bounds are aligned UTC timestamps with half-open `[start, end)` semantics. History and analysis default to 500 bars, backtests default to 1,000, and requests are capped at 50,000 bars by default. Yahoo intraday, equities, derivatives, credentials, and order placement remain unsupported.
- Kept `md_price_bars` daily-only and added independent `md_intraday_series` and `md_intraday_bars` metadata in the same SQLite or PostgreSQL database. Per-symbol/interval generations, continuous coverage, adjacent-range merging, stale provisional-tail refreshes, failed-refresh preservation, and generation-checked commits prevent incomplete or older concurrent responses from replacing accepted data. Disjoint requests replace active coverage without deleting physical bars.
- Added separate CCXT intraday pagination with independent page limits, exact page-boundary handling, duplicate/non-advancing-page protection, and bounded retries for transient network and rate-limit failures. CCXT remains lazy under the `crypto` extra; core registration does not require it, and exchange-qualified calls without it return the actionable `uv sync --extra crypto` installation message.
- Wired one `IntradayMarketDataService` through real server assembly for history, technical analysis, and optional backtesting. Intraday analysis reuses the existing indicators and observed levels with bar-based windows and UTC metadata. Intraday backtests reuse the 12 rule-based strategy templates, map intervals to `1min`, `5min`, `15min`, `1h`, or `4h`, preserve timezone-aware result timestamps, and use `year_freq="365D"`. Daily backtests retain `freq="D"` and `year_freq="252D"`.
- Updated the README, architecture, API reference, setup/testing runbooks, quality notes, environment example, design record, exact package/server/e2e inventory assertions, and offline regressions. The installed-core-wheel network guard now creates the Windows asyncio self-pipe before blocking provider connections.

**Verify / operate:**
- Install the full surface with `python -m uv sync --extra dev --extra backtesting --extra research --extra crypto`. Public spot history, analysis, and backtesting require no exchange credentials; the intraday backtest requires both `backtesting` and `crypto`.
- The expanded focused suite passed 104 tests. The final full suite finished with 1,896 passed, 6 skipped, 12 failed, and 14 deselected: 49 more passing tests than the Phase 2 run, with the same 12 pre-existing Windows portability failures involving `SIGUSR1`, `os.fchmod`, open temporary files, and POSIX path assertions. No new full-suite failures remain.
- Ruff, formatting, all 14 import-linter contracts, the documentation catalog, and `uv lock --check` pass. `ty` reports only the same four pre-existing Windows-only `SIGUSR1`, `faulthandler.register`, and `os.fchmod` diagnostics.
- Credential-free public smoke calls through real MCP assembly succeeded with CCXT 4.5.96 for six aligned UTC candles at every interval, an explicit end-exclusive range, 220-bar `1h` analysis, and a 240-bar `5m` backtest reporting `5min` frequency and `365D` annualization. The assembled server exposed exactly 40 core, 13 backtesting, and 3 research tools.
- A freshly built non-editable core wheel passed outside the checkout with CCXT, vectorbt, scikit-learn, and research packages absent. It registered 40 core tools, completed an offline portfolio call, and returned the crypto installation instruction from the registered intraday history tool without opening a provider connection.

**Files:** `maverick/market_data/service_intraday.py`, `maverick/market_data/data_intraday.py`, `maverick/market_data/crypto.py`, `maverick/technical/service.py`, `maverick/backtesting/service_intraday.py`, `maverick/backtesting/engine.py`, `maverick/server/assembly.py`, `tests/`, `README.md`, `ARCHITECTURE.md`, `docs/`, `.env.example`, `pyproject.toml`.

## 2026-12-06 — Corrected crypto weekends and added public CCXT daily data

**Project:** `maverick-mcp`
**When:** 2026-12-06 00:18 PST
**Summary:** Yahoo crypto history now includes every UTC calendar date, and the optional `crypto` extra adds credential-free CCXT spot quotes and daily OHLCV through the existing 53 MCP tools and daily-bar cache.

**Details:**
- Fixed the BTC-USD weekend defect: a request for 2026-11-01 through 2026-11-07 previously returned five NYSE weekday bars and now returns all seven UTC dates. Requests also repair older weekday-only snapshots when the requested UTC coverage exposes missing weekend dates. The current UTC date remains provisional until the next UTC date.
- Added the `crypto = ["ccxt>=4.5.0"]` optional extra. Canonical spot symbols such as `BINANCE:BTC/USDT` route to public exchange tickers and paginated, exclusive-end UTC daily candles. CCXT imports lazily, so a base installation keeps Yahoo support and reports `uv sync --extra crypto` only for exchange-qualified requests. No exchange credentials, order placement, intraday storage, or additional MCP tools were added.
- Reused daily history storage with 38-digit, 18-decimal OHLCV columns for low-priced assets and fractional base-asset volume. Integral stock volumes remain integers in payloads without an intermediate float conversion. Existing PostgreSQL symbol, price, and volume columns widen automatically on market-data service startup; existing SQLite values and tables remain usable without a rebuild.
- Added offline regression coverage for UTC weekends, legacy-cache repair, provisional bars, CCXT symbol validation, quotes, pagination, UTC normalization, optional imports, routing, and precision. CI and installation commands now include the crypto extra where the full surface is intended, while the core-wheel check verifies that CCXT remains absent from a base install.

**Verify / operate:**
- Install the complete environment with `python -m uv sync --extra dev --extra backtesting --extra research --extra crypto`; the installed CCXT version is 4.5.96. Base installations do not need CCXT unless they request `EXCHANGE:BASE/QUOTE` symbols.
- Focused provider, service, storage, and assembly tests passed (99 tests). The full suite finished with 1,847 passed, 6 skipped, 12 failed, and 14 deselected: 24 more passing tests than the established baseline, with the same 12 pre-existing Windows portability failures and no new failures.
- Ruff, formatting, all 14 import-linter contracts, the documentation catalog, and `uv lock --check` pass. `ty` reports only the same four pre-existing Windows-only `SIGUSR1`, `faulthandler.register`, and `os.fchmod` diagnostics.
- Public smoke calls without credentials succeeded for Yahoo `BTC-USD` and Binance `BTC/USDT`, including all seven daily dates and current quotes. Real OpenCode calls through `tools["maverick-mcp"]` also returned both seven-day histories and both quotes. `opencode mcp list` reports `maverick-mcp` connected, and the server still registers 38 core, 12 backtesting, and 3 research tools.

**Files:** `maverick/market_data/crypto.py`, `maverick/market_data/service.py`, `maverick/market_data/data.py`, `maverick/market_data/types.py`, `maverick/server/assembly.py`, `pyproject.toml`, `uv.lock`, `tests/market_data/`, `tests/structure/test_package.py`, `README.md`, `ARCHITECTURE.md`, `docs/runbooks/database-setup.md`, `.github/workflows/ci.yml`.

## 2026-12-05 — Full local setup and OpenCode V2 registration

**Project:** `maverick-mcp`
**When:** 2026-12-05 20:30 PST
**Summary:** Installed the complete MaverickMCP development environment, connected the checkout globally to OpenCode V2 alongside the existing TradingView MCP, and established the test baseline before crypto changes.

**Details:**
- Installed `uv` 0.13.13 for the current user and created `.venv` with Python 3.12.10 plus the `dev`, `backtesting`, and `research` extras. The install contains 187 packages and all core and optional imports succeed.
- Created the local `.env` from `.env.example`; `.env`, `.venv`, and the SQLite databases are Git-ignored. No credentials were committed or printed.
- Registered `maverick-mcp` in the global OpenCode configuration with an absolute `uv.exe` path, `uv run --no-sync --directory` for stable `.env` and database resolution without editable-package rebuilds locking the running Windows executable, and explicit MCP protocol `2026-07-28`. OpenCode 2.4.3 reports both `maverick-mcp` and `tradingview` connected.
- Updated the OpenCode runbook from the obsolete V1 `mcp`/`enabled` shape to the V2 `mcp.servers`/`disabled` schema and documented the FastMCP 4.1.3 protocol requirement.
- Verified 53 registered tools: 38 core, 12 backtesting, and 3 research. Live AAPL and BTC-USD quote calls succeeded through MaverickMCP, a BTC-USD quote succeeded through the global OpenCode connection, and TradingView returned BINANCE:BTCUSDT daily bars.
- Confirmed a crypto calendar defect: a BTC-USD daily-history request spanning Sunday through Saturday returned only five NYSE-session bars, dropping weekend crypto trading. The recommended sequence is 24/7 crypto calendar handling first, CCXT public exchange data second, and intraday storage/service support third. Keep TradingView as a separate MCP composed by OpenCode rather than proxying its OAuth service through MaverickMCP.
- Identified existing Hyperliquid and Bitunix credential variable names in `hyperliquid-bot/.env` without printing their values. No exchange secrets were copied because MaverickMCP has no exchange settings or tools that consume them yet; authenticated exchange access should be read-only and explicitly scoped.
- Baseline pytest result: 1,823 passed, 6 skipped, 12 failed, and 14 deselected. The failures are pre-existing Windows portability issues in evaluation/diagnostic utilities and path assertions, including `signal.SIGUSR1`, `os.fchmod`, open temporary files, and POSIX path separators. Ruff, formatting, all 14 import-linter contracts, and the documentation catalog check pass. `ty` reports four matching Windows-only API diagnostics.

**Verify / operate:**
- Install or resync with `python -m uv sync --extra dev --extra backtesting --extra research`.
- Run unit tests with `python -m uv run pytest`; the Windows baseline above is expected until the recorded portability debt is fixed.
- Run `opencode mcp list` and expect `maverick-mcp` and `tradingview` to show `connected`.
- From any OpenCode project, call `maverick-mcp` tools through Code Mode, for example `tools["maverick-mcp"].market_data_get_quote({ticker: "BTC-USD"})`.
- No separate STDIO server process or OpenCode restart is needed; configuration changes apply live.

**Files:** `.env` (local only), `docs/runbooks/mcp-clients.md`, `docs/exec-plans/tech-debt-tracker.md`, `docs/CATALOG.md`, `CHANGELOG.md`; global OpenCode config at `C:\Users\c_sia\.config\opencode\opencode.jsonc`.
