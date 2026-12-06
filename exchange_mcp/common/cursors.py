"""Small, bounded, opaque cursors for stable fill-history pagination."""

import base64
import binascii
import json
from typing import Any

from exchange_mcp.common.errors import ExchangeError

_MAX_CURSOR_CHARS = 4096


def encode_cursor(kind: str, payload: dict[str, Any]) -> str:
    raw = json.dumps(
        {"kind": kind, "version": 1, **payload},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str, kind: str) -> dict[str, Any]:
    if not cursor or len(cursor) > _MAX_CURSOR_CHARS:
        raise ExchangeError("Invalid pagination cursor.")
    try:
        padding = "=" * (-len(cursor) % 4)
        raw = base64.b64decode(
            cursor + padding,
            altchars=b"-_",
            validate=True,
        )
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError, binascii.Error, json.JSONDecodeError):
        raise ExchangeError("Invalid pagination cursor.") from None
    if (
        not isinstance(payload, dict)
        or payload.get("kind") != kind
        or payload.get("version") != 1
    ):
        raise ExchangeError("Pagination cursor does not belong to this tool.")
    return payload


def cursor_int(payload: dict[str, Any], key: str, *, minimum: int = 0) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ExchangeError("Invalid pagination cursor contents.")
    return value
