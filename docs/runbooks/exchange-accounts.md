# Read-only exchange account MCP servers

Two independent MCP processes expose exchange account data alongside the existing
`maverick-mcp` server. Each runs as a separate STDIO process and registers its own
tools in OpenCode.

| Server | Entry point | Tools | What it reads |
| --- | --- | --- | --- |
| `maverick-mcp` | `maverick-mcp` | 56 (40 core + 13 backtesting + 3 research) | Public market data, portfolio, analysis |
| `hyperliquid` | `hyperliquid-mcp` | 3 | Public-address perpetual and spot balances, positions, fills |
| `bitunix` | `bitunix-mcp` | 3 | Signed USDT-futures balances, positions, fills |

## Security boundary

- **No trading.** Neither server can place, cancel, or modify orders, transfer funds,
  or withdraw. Only read endpoints are implemented.
- **Hyperliquid** uses only the public account address (`HYPERLIQUID_ADDRESS`). No
  private key is read, stored, or required.
- **Bitunix** credentials are stored in Windows Credential Manager under
  `MaverickMCP.Bitunix` (`api-key` and `api-secret`). They are never read from `.env`
  or printed.
- All monetary values are returned as decimal strings, never lossy floats.
- HTTP error responses are not retained in error messages.
- Every tool declares `readOnlyHint: true` and `destructiveHint: false`.

## Credential setup

The setup script reads only three allowlisted keys from the source `.env` file and
copies only the public address into the destination `.env`:

```bash
# Dry run: validates field presence without changing anything
uv run python scripts/configure_exchange_credentials.py

# Apply: imports Bitunix credentials into Credential Manager and writes the
# public Hyperliquid address into .env
uv run python scripts/configure_exchange_credentials.py --apply

# Check: verifies existing configuration without displaying values
uv run python scripts/configure_exchange_credentials.py --check
```

By default the script reads from `../hyperliquid-bot/.env` and writes to the project
`.env`. Override with `--source` and `--env-file`.

### Manual Credential Manager setup

If you do not have a source `.env`, store Bitunix credentials interactively:

```python
import getpass, keyring
keyring.set_password("MaverickMCP.Bitunix", "api-key", getpass.getpass("API key: "))
keyring.set_password("MaverickMCP.Bitunix", "api-secret", getpass.getpass("API secret: "))
```

Then set the public Hyperliquid address in `.env`:

```
HYPERLIQUID_ADDRESS=0x...your_public_address...
```

## Configuration reference

| Variable | Default | Purpose |
| --- | --- | --- |
| `HYPERLIQUID_ADDRESS` | (none) | Public 0x account address for balance/position/fill reads |
| `HYPERLIQUID_API_URL` | `https://api.hyperliquid.xyz` | Override the API host |
| `HYPERLIQUID_TESTNET` | `false` | Use the Hyperliquid testnet host; ignored when `HYPERLIQUID_API_URL` is set |
| `HYPERLIQUID_TIMEOUT_SECONDS` | `20` | HTTP timeout (1–120) |
| `BITUNIX_API_URL` | `https://fapi.bitunix.com` | Bitunix futures API host |
| `BITUNIX_TIMEOUT_SECONDS` | `20` | HTTP timeout (1–120) |

Bitunix credentials are never read from environment variables.

## Tool reference

### Hyperliquid (3 tools)

| Tool | Description |
| --- | --- |
| `hyperliquid_get_balances` | Perpetual margin summary and spot balances. Perpetual and spot are separate views; unified-account collateral appears in spot and must not be summed twice. |
| `hyperliquid_get_positions` | Open perpetual positions with side, size, entry price, leverage, PnL, and liquidation price. |
| `hyperliquid_get_fill_history` | Perpetual and spot fills in a UTC window, oldest first. Supports `coin` filter and cursor pagination. The exchange limits history to the 10,000 most recent fills and 2,000 rows per response. |

Fill history parameters: `start` (ISO 8601, default 7 days ago), `end` (default now),
`coin` (optional filter), `limit` (1–2000, default 100), `cursor` (pass `next_cursor`
from the previous response).

### Bitunix (3 tools)

| Tool | Description |
| --- | --- |
| `bitunix_get_balances` | USDT-futures account balance including available, frozen, margin, and unrealized PnL. |
| `bitunix_get_positions` | Pending USDT-futures positions. Optional `symbol` filter (e.g. `BTCUSDT`). |
| `bitunix_get_fill_history` | Signed USDT-futures trade history, newest first. Supports `symbol` filter and cursor pagination. |

Fill history parameters: `start` (ISO 8601, default 7 days ago), `end` (default now),
`symbol` (optional filter), `limit` (1–100, default 100), `cursor` (pass `next_cursor`
from the previous response).

Both fill-history tools freeze the end timestamp on the first call so that new fills
cannot shift a pagination run. Pass only `cursor` for subsequent pages; do not
re-specify `start`, `end`, or the symbol/coin filter.

## Verification

```bash
# Run offline exchange MCP tests
uv run pytest tests/exchange_mcp tests/server/test_exchange_assembly.py -q

# Check OpenCode connections
opencode mcp list
```

Expected: all three servers show `connected`, and each new server exposes exactly
three tools with read-only annotations.
