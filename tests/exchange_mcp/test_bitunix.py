import httpx
import pytest

from exchange_mcp.bitunix.client import (
    BitunixClient,
    auth_headers,
    canonical_query,
    generate_signature,
)
from exchange_mcp.common.config import HttpSettings
from exchange_mcp.common.credentials import (
    BITUNIX_API_KEY_ACCOUNT,
    BITUNIX_API_SECRET_ACCOUNT,
    BITUNIX_SERVICE,
)
from exchange_mcp.common.errors import ExchangeError

API_KEY = "test-public-api-key"
API_SECRET = "test-private-api-secret"
SETTINGS = HttpSettings(
    base_url="https://fapi.bitunix.com", timeout_seconds=1, retries=0
)


class FakeStore:
    def __init__(self, key=API_KEY, secret=API_SECRET):
        self.values = {
            (BITUNIX_SERVICE, BITUNIX_API_KEY_ACCOUNT): key,
            (BITUNIX_SERVICE, BITUNIX_API_SECRET_ACCOUNT): secret,
        }

    def get_password(self, service, account):
        return self.values.get((service, account))


def make_client(handler, store=None):
    return BitunixClient(
        settings=SETTINGS,
        credential_store=store or FakeStore(),
        transport=httpx.MockTransport(handler),
    )


def response(data, code=0, msg="Success"):
    return httpx.Response(200, json={"code": code, "data": data, "msg": msg})


def test_official_double_sha256_signature_example():
    signature = generate_signature(
        "yourApiKey",
        "yourSecretKey",
        "123456",
        "20241120123045",
        "id1uid200",
    )
    assert signature == (
        "77ab6883fc3c27d14e3b626356781ebc2b8f5ab3efbee311f9151ce951ffcbaa"
    )


def test_query_sorting_and_deterministic_auth_headers():
    params = {"skip": 0, "endTime": 20, "startTime": 10, "reduceOnly": False}
    query = canonical_query(params)
    assert query == "endTime20reduceOnlyfalseskip0startTime10"
    headers = auth_headers(
        API_KEY,
        API_SECRET,
        query,
        nonce="fixed-nonce",
        timestamp="1700000000000",
    )
    assert headers["api-key"] == API_KEY
    assert headers["nonce"] == "fixed-nonce"
    assert headers["sign"] == generate_signature(
        API_KEY, API_SECRET, "fixed-nonce", "1700000000000", query
    )


async def test_balances_use_signed_get_and_normalize_official_list_response():
    captured = []

    def handler(request):
        captured.append(request)
        return response(
            [
                {
                    "marginCoin": "USDT",
                    "available": "1000.00",
                    "frozen": "5.00",
                    "margin": "10.00",
                    "transfer": "995.00",
                    "positionMode": "HEDGE",
                    "crossUnrealizedPNL": "2.00",
                    "isolationUnrealizedPNL": "-0.50",
                    "bonus": "0.00",
                }
            ]
        )

    result = await make_client(handler).balances()

    request = captured[0]
    assert request.method == "GET"
    assert request.url.path == "/api/v1/futures/account"
    assert request.url.params["marginCoin"] == "USDT"
    assert request.headers["api-key"] == API_KEY
    expected_query = canonical_query({"marginCoin": "USDT"})
    assert request.headers["sign"] == generate_signature(
        API_KEY,
        API_SECRET,
        request.headers["nonce"],
        request.headers["timestamp"],
        expected_query,
    )
    assert result["balances"][0]["position_margin"] == "10.00"
    assert result["balances"][0]["isolation_unrealized_pnl"] == "-0.50"


async def test_positions_optional_symbol_and_field_normalization():
    captured = []

    def handler(request):
        captured.append(request)
        return response(
            [
                {
                    "positionId": "p1",
                    "symbol": "BTCUSDT",
                    "qty": "0.50",
                    "entryValue": "30000.00",
                    "side": "LONG",
                    "positionMode": "HEDGE",
                    "marginMode": "ISOLATION",
                    "leverage": 20,
                    "fee": "0.10",
                    "funding": "-0.20",
                    "realizedPNL": "1.00",
                    "margin": "1500.00",
                    "unrealizedPNL": "2.00",
                    "liqPrice": "25000.00",
                    "marginRate": "0.05",
                    "avgOpenPrice": "60000.00",
                    "ctime": 1691382137448,
                    "mtime": 1691382137449,
                }
            ]
        )

    result = await make_client(handler).positions("btcusdt")

    assert captured[0].url.params["symbol"] == "BTCUSDT"
    assert result["positions"][0]["quantity"] == "0.50"
    assert result["positions"][0]["created_at"] == "2023-08-07T04:22:17.448000Z"


async def test_fill_cursor_freezes_window_and_advances_skip():
    requests = []

    def handler(request):
        requests.append(request)
        skip = int(request.url.params["skip"])
        if skip == 0:
            return response(
                {
                    "tradeList": [
                        {
                            "tradeId": "3",
                            "orderId": "o3",
                            "symbol": "BTCUSDT",
                            "qty": "0.03",
                            "price": "61000.00",
                            "side": "SELL",
                            "ctime": 3000,
                        },
                        {
                            "tradeId": "2",
                            "orderId": "o2",
                            "symbol": "BTCUSDT",
                            "qty": "0.02",
                            "price": "60000.00",
                            "side": "BUY",
                            "ctime": 2000,
                        },
                    ],
                    "total": 3,
                }
            )
        assert skip == 2
        return response(
            {
                "tradeList": [
                    {
                        "tradeId": "1",
                        "orderId": "o1",
                        "symbol": "BTCUSDT",
                        "qty": "0.01",
                        "price": "59000.00",
                        "side": "BUY",
                        "ctime": 1000,
                    }
                ],
                "total": 3,
            }
        )

    client = make_client(handler)
    first = await client.fills(
        start="1970-01-01T00:00:01Z",
        end="1970-01-01T00:00:04Z",
        symbol="BTCUSDT",
        limit=2,
    )
    second = await client.fills(cursor=first["next_cursor"], limit=2)

    assert [row["trade_id"] for row in first["fills"]] == ["3", "2"]
    assert [row["trade_id"] for row in second["fills"]] == ["1"]
    assert first["truncated"] is True
    assert second["next_cursor"] is None
    assert [request.url.params["endTime"] for request in requests] == ["4000", "4000"]
    assert requests[1].url.params["limit"] == "2"


async def test_api_error_redacts_both_credentials():
    secret_message = f"rejected {API_KEY} and {API_SECRET}"

    with pytest.raises(ExchangeError) as caught:
        await make_client(
            lambda request: response(None, code=10001, msg=secret_message)
        ).balances()

    text = str(caught.value)
    assert API_KEY not in text
    assert API_SECRET not in text
    assert "[redacted]" in text


async def test_missing_credentials_fail_before_network():
    def handler(request):
        raise AssertionError("network must not be called")

    with pytest.raises(ExchangeError, match="Credential Manager"):
        await make_client(handler, store=FakeStore(key=None, secret=None)).balances()
