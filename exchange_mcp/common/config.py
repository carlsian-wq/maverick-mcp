"""Environment configuration for independent exchange MCP processes."""

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from exchange_mcp.common.errors import ExchangeError

DEFAULT_HYPERLIQUID_API_URL = "https://api.hyperliquid.xyz"
DEFAULT_HYPERLIQUID_TESTNET_API_URL = "https://api.hyperliquid-testnet.xyz"
DEFAULT_BITUNIX_API_URL = "https://fapi.bitunix.com"


def _clean_env(name: str, default: str | None = None) -> str | None:
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.split("#", 1)[0].strip()
    return value or default


def _flag(name: str) -> bool:
    raw = (_clean_env(name, "false") or "false").lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ExchangeError(f"{name} must be true or false.")


def _timeout(prefix: str) -> float:
    raw = _clean_env(f"{prefix}_TIMEOUT_SECONDS", "20")
    try:
        value = float(raw or "20")
    except ValueError as exc:
        raise ExchangeError(f"{prefix}_TIMEOUT_SECONDS must be a number.") from exc
    if not 1 <= value <= 120:
        raise ExchangeError(f"{prefix}_TIMEOUT_SECONDS must be between 1 and 120.")
    return value


def _api_url(prefix: str, default: str) -> str:
    value = (_clean_env(f"{prefix}_API_URL", default) or default).rstrip("/")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ExchangeError(f"{prefix}_API_URL must be an absolute HTTPS URL.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ExchangeError(
            f"{prefix}_API_URL cannot contain credentials, a query, or a fragment."
        )
    return value


@dataclass(frozen=True)
class HttpSettings:
    base_url: str
    timeout_seconds: float
    retries: int = 2


def hyperliquid_settings() -> tuple[HttpSettings, str | None]:
    default_url = (
        DEFAULT_HYPERLIQUID_TESTNET_API_URL
        if _flag("HYPERLIQUID_TESTNET")
        else DEFAULT_HYPERLIQUID_API_URL
    )
    settings = HttpSettings(
        base_url=_api_url("HYPERLIQUID", default_url),
        timeout_seconds=_timeout("HYPERLIQUID"),
    )
    address = _clean_env("HYPERLIQUID_ADDRESS")
    return settings, address


def bitunix_settings() -> HttpSettings:
    return HttpSettings(
        base_url=_api_url("BITUNIX", DEFAULT_BITUNIX_API_URL),
        timeout_seconds=_timeout("BITUNIX"),
    )
