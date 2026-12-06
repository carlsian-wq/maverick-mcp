# Self-Contained Local Setup

This runbook sets up MaverickMCP as a local personal-use financial analysis MCP
server, from a source checkout, with every optional extra enabled.

## Prerequisites

- Python 3.12+
- `uv`
- Redis optional
- PostgreSQL optional; SQLite works out of the box

No market-data API key is required: Yahoo and CCXT use public endpoints only.
CCXT exchange credentials are neither read nor needed. TA-Lib is not required
either -- every indicator is computed in `maverick/technical/indicators.py`
with pandas and numpy, so there is no system library to compile. The optional backtesting extra ships prebuilt
numba and llvmlite wheels for Linux, Windows, and Apple Silicon; on an Intel
Mac, uv builds llvmlite from source, which needs an LLVM toolchain.

## Install

```bash
git clone https://github.com/wshobson/maverick-mcp.git
cd maverick-mcp
uv sync --extra dev --extra backtesting --extra research --extra crypto
cp .env.example .env
```

Optional BYOK LLM keys for research and `backtesting_parse_strategy` (leave
unset to run without them):

```bash
LLM_PROVIDER=anthropic
LLM_API_KEY=your_provider_key
LLM_MODEL=claude-sonnet-4-6
```

Optional research search key:

```bash
EXA_API_KEY=your_exa_key
```

## Database

No setup script is needed; schema is created on first use. See
[`database-setup.md`](database-setup.md) for detail.

SQLite (default):

```bash
export DATABASE_URL=sqlite:///maverick.db
```

PostgreSQL:

```bash
createdb maverick
export DATABASE_URL=postgresql://localhost/maverick
```

## Start MCP Server

```bash
make dev-stdio
```

For HTTP bridge workflows:

```bash
make dev
```

The server is now available at `http://localhost:8003/mcp` (streamable
HTTP) or over stdio, per `--transport`.

## Bring In Market Data

There is no bulk seed step. Call market-data tools for the tickers you care
about (this also registers them for screening):

```text
"Get the price history for AAPL, MSFT, and NVDA"
"Run the Maverick bullish screen"
"Get 500 1h candles for BINANCE:BTC/USDT and run full intraday analysis"
"Backtest sma_cross on 1000 5m candles for BINANCE:BTC/USDT"
```

Intraday requests require canonical public CCXT spot symbols and support `1m`,
`5m`, `15m`, `1h`, and `4h`. They use UTC, half-open datetime bounds and the
separate intraday cache described in [`database-setup.md`](database-setup.md#intraday-crypto-coverage).
No exchange credentials are needed.

## Validate

```bash
make test
make lint
make typecheck
make docs-check
```

For external-provider validation, set the relevant API keys and run explicit
focused tests instead of relying on the default unit-test command.
