# Changelog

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
