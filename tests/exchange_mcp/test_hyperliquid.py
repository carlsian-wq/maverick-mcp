import json

import httpx
import pytest

from exchange_mcp.common.config import HttpSettings
from exchange_mcp.common.errors import ExchangeError
from exchange_mcp.hyperliquid.client import HyperliquidClient

ADDRESS = "0x" + "1" * 40
SETTINGS = HttpSettings(
    base_url="https://api.hyperliquid.xyz", timeout_seconds=1, retries=0
)


def make_client(handler, address=ADDRESS):
    return HyperliquidClient(
        settings=SETTINGS,
        address=address,
        transport=httpx.MockTransport(handler),
    )


def response(payload):
    return httpx.Response(200, json=payload)


async def test_balances_read_perpetual_and_spot_without_double_counting():
    request_types = set()

    def handler(request):
        body = json.loads(request.content)
        request_types.add(body["type"])
        assert body["user"] == ADDRESS
        if body["type"] == "clearinghouseState":
            return response(
                {
                    "marginSummary": {
                        "accountValue": "1000.10",
                        "totalMarginUsed": "25.00",
                        "totalNtlPos": "500.00",
                        "totalRawUsd": "975.10",
                    },
                    "crossMarginSummary": {},
                    "withdrawable": "900.10",
                }
            )
        assert body["type"] == "spotClearinghouseState"
        return response(
            {
                "balances": [
                    {
                        "coin": "USDC",
                        "token": 0,
                        "total": "100.25",
                        "hold": "10.25",
                        "entryNtl": "100.00",
                    }
                ]
            }
        )

    result = await make_client(handler).balances()

    assert request_types == {"clearinghouseState", "spotClearinghouseState"}
    assert result["perpetual"]["margin_summary"]["account_value"] == "1000.10"
    assert result["spot"][0]["available"] == "90.00"
    assert "must not be summed twice" in result["aggregation_note"]


async def test_positions_normalize_signed_sizes_and_ignore_empty_rows():
    def handler(request):
        return response(
            {
                "assetPositions": [
                    {"position": {"coin": "EMPTY", "szi": "0"}},
                    {
                        "position": {
                            "coin": "ETH",
                            "szi": "-2.50",
                            "entryPx": "2000.00",
                            "positionValue": "5500.00",
                            "unrealizedPnl": "-500.00",
                            "returnOnEquity": "-0.1",
                            "liquidationPx": "2400.00",
                            "marginUsed": "250.00",
                            "maxLeverage": 50,
                            "leverage": {
                                "type": "isolated",
                                "value": 20,
                                "rawUsd": "-250.00",
                            },
                            "cumFunding": {
                                "allTime": "-2.0",
                                "sinceOpen": "-1.0",
                                "sinceChange": "0.1",
                            },
                        }
                    },
                ]
            }
        )

    result = await make_client(handler).positions()

    assert result["count"] == 1
    position = result["positions"][0]
    assert position["side"] == "short"
    assert position["size"] == "2.50"
    assert position["signed_size"] == "-2.50"
    assert position["leverage"]["value"] == 20


async def test_fill_cursor_preserves_same_millisecond_fills_and_fixed_window():
    starts = []
    rows = [
        {"time": 1002, "tid": 4},
        {"time": 1000, "tid": 2},
        {"time": 1000, "tid": 1},
        {"time": 1000, "tid": 3},
    ]
    for row in rows:
        row.update(
            {
                "oid": row["tid"] + 10,
                "coin": "ETH",
                "side": "B",
                "px": "2000.00",
                "sz": "0.01",
                "time": row["time"],
            }
        )

    def handler(request):
        body = json.loads(request.content)
        starts.append(body["startTime"])
        assert body["endTime"] == 2000
        selected = [row for row in rows if body["startTime"] <= row["time"] <= 2000]
        return response(selected)

    client = make_client(handler)
    first = await client.fills(
        start="1970-01-01T00:00:01Z",
        end="1970-01-01T00:00:02Z",
        limit=2,
    )
    second = await client.fills(cursor=first["next_cursor"], limit=2)

    assert [row["trade_id"] for row in first["fills"]] == [1, 2]
    assert [row["trade_id"] for row in second["fills"]] == [3, 4]
    assert first["truncated"] is True
    assert second["truncated"] is False
    assert second["window"] == first["window"]
    assert starts == [1000, 1000]


async def test_full_exchange_page_without_coin_match_advances_to_later_match():
    rows = [
        {
            "time": 1000 + index,
            "tid": index + 1,
            "oid": index + 1,
            "coin": "BTC",
            "side": "B",
            "px": "1",
            "sz": "1",
        }
        for index in range(2000)
    ]
    rows.append(
        {
            "time": 3000,
            "tid": 2001,
            "oid": 2001,
            "coin": "ETH",
            "side": "B",
            "px": "1",
            "sz": "1",
        }
    )

    def handler(request):
        body = json.loads(request.content)
        eligible = sorted(
            (
                row
                for row in rows
                if body["startTime"] <= row["time"] <= body["endTime"]
            ),
            key=lambda row: (row["time"], row["tid"]),
        )
        return response(eligible[:2000])

    client = make_client(handler)
    first = await client.fills(
        start="1970-01-01T00:00:01Z",
        end="1970-01-01T00:00:04Z",
        coin="ETH",
    )
    second = await client.fills(cursor=first["next_cursor"])

    assert first["count"] == 0
    assert first["truncated"] is True
    assert [row["trade_id"] for row in second["fills"]] == [2001]
    assert second["truncated"] is False


def test_missing_public_address_is_actionable_and_does_no_io(monkeypatch):
    monkeypatch.delenv("HYPERLIQUID_ADDRESS", raising=False)

    def handler(request):
        raise AssertionError("network must not be called")

    with pytest.raises(ExchangeError, match="HYPERLIQUID_ADDRESS"):
        make_client(handler, address=None)._address()


def test_invalid_address_is_rejected_before_request():
    client = make_client(lambda request: None, address="not-an-address")
    with pytest.raises(ExchangeError, match="public 0x account address"):
        client._address()
