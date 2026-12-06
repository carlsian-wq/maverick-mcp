"""Configure read-only exchange MCP credentials without displaying their values."""

import argparse
import io
import re
from pathlib import Path

from dotenv import dotenv_values, set_key

from exchange_mcp.common.config import DEFAULT_HYPERLIQUID_API_URL
from exchange_mcp.common.credentials import (
    BITUNIX_API_KEY_ACCOUNT,
    BITUNIX_API_SECRET_ACCOUNT,
    BITUNIX_SERVICE,
    KeyringStore,
    bitunix_credentials,
)
from exchange_mcp.common.errors import ExchangeError

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT.parent / "hyperliquid-bot" / ".env"
SOURCE_KEYS = frozenset(
    {"BITUNIX_API_KEY", "BITUNIX_API_SECRET", "HYPERLIQUID_ADDRESS"}
)
_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")


def read_selected_env(
    path: Path, allowed: frozenset[str] = SOURCE_KEYS
) -> dict[str, str]:
    """Parse only allowlisted lines; unrelated secret lines never enter dotenv."""
    if not path.is_file():
        raise ExchangeError(f"Configuration file does not exist: {path}")
    selected: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        candidate = line.removeprefix("export ").lstrip()
        key = candidate.split("=", 1)[0].strip()
        if key not in allowed or "=" not in candidate:
            continue
        parsed = dotenv_values(stream=io.StringIO(candidate))
        value = parsed.get(key)
        if value is not None:
            selected[key] = value.strip()
    return selected


def _source_values(source: Path) -> dict[str, str]:
    values = read_selected_env(source)
    missing = sorted(key for key in SOURCE_KEYS if not values.get(key))
    if missing:
        raise ExchangeError(f"Missing required source fields: {', '.join(missing)}")
    if not _ADDRESS.fullmatch(values["HYPERLIQUID_ADDRESS"]):
        raise ExchangeError(
            "The source Hyperliquid address is not a public 0x address."
        )
    return values


def _check(destination: Path, store: KeyringStore) -> None:
    bitunix_credentials(store)
    address = read_selected_env(destination, frozenset({"HYPERLIQUID_ADDRESS"})).get(
        "HYPERLIQUID_ADDRESS", ""
    )
    if not _ADDRESS.fullmatch(address):
        raise ExchangeError("The destination .env has no valid HYPERLIQUID_ADDRESS.")
    print("Credential and public-address checks passed; no values were displayed.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Import only the two Bitunix credentials into Windows Credential Manager "
            "and copy only the public Hyperliquid address into the local .env."
        )
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--apply", action="store_true", help="Apply the local changes.")
    parser.add_argument(
        "--check", action="store_true", help="Check existing configuration."
    )
    args = parser.parse_args(argv)
    store = KeyringStore()
    try:
        if args.check:
            _check(args.env_file, store)
            return
        values = _source_values(args.source)
        if not args.apply:
            print(
                "Dry run passed: both Bitunix credential fields and the public "
                "Hyperliquid address are present. Re-run with --apply to configure."
            )
            return
        store.set_password(
            BITUNIX_SERVICE,
            BITUNIX_API_KEY_ACCOUNT,
            values["BITUNIX_API_KEY"],
        )
        store.set_password(
            BITUNIX_SERVICE,
            BITUNIX_API_SECRET_ACCOUNT,
            values["BITUNIX_API_SECRET"],
        )
        args.env_file.parent.mkdir(parents=True, exist_ok=True)
        set_key(
            str(args.env_file),
            "HYPERLIQUID_ADDRESS",
            values["HYPERLIQUID_ADDRESS"],
            quote_mode="never",
        )
        set_key(
            str(args.env_file),
            "HYPERLIQUID_API_URL",
            DEFAULT_HYPERLIQUID_API_URL,
            quote_mode="never",
        )
        _check(args.env_file, store)
        print(
            f"Configured {BITUNIX_SERVICE} in Windows Credential Manager and updated "
            "only non-secret Hyperliquid settings in .env."
        )
    except ExchangeError as exc:
        raise SystemExit(f"Exchange credential setup failed: {exc}") from None


if __name__ == "__main__":
    main()
