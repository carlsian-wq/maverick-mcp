"""Mechanical read-only and packaging rules for exchange account MCPs."""

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "exchange_mcp"
ALLOWED_PATHS = {
    "/info",
    "/api/v1/futures/account",
    "/api/v1/futures/position/get_pending_positions",
    "/api/v1/futures/trade/get_history_trades",
}


def test_every_exchange_endpoint_is_an_allowlisted_read_path():
    paths = {
        node.value
        for file in PACKAGE.rglob("*.py")
        for node in ast.walk(ast.parse(file.read_text()))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.startswith(("/api/", "/info"))
    }
    assert paths == ALLOWED_PATHS


def test_http_helpers_use_only_hyperliquid_info_post_or_bitunix_get():
    calls = []
    for file in (PACKAGE / "hyperliquid").rglob("*.py"):
        calls.extend((file, node) for node in ast.walk(ast.parse(file.read_text())))
    for file in (PACKAGE / "bitunix").rglob("*.py"):
        calls.extend((file, node) for node in ast.walk(ast.parse(file.read_text())))
    for file, node in calls:
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "request_json":
            method = node.args[2]
            path = node.args[3]
            assert isinstance(method, ast.Constant)
            if "hyperliquid" in file.parts:
                assert isinstance(path, ast.Constant)
                assert (method.value, path.value) == ("POST", "/info")
            else:
                assert method.value == "GET"
                assert (isinstance(path, ast.Name) and path.id == "path") or (
                    isinstance(path, ast.Constant)
                    and path.value in ALLOWED_PATHS - {"/info"}
                )
        if (
            "bitunix" in file.parts
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_get"
        ):
            path = node.args[0]
            assert (
                isinstance(path, ast.Name)
                and path.id in {"_ACCOUNT_PATH", "_POSITIONS_PATH", "_FILLS_PATH"}
            ) or (
                isinstance(path, ast.Constant)
                and path.value in ALLOWED_PATHS - {"/info"}
            )
        if isinstance(node.func, ast.Attribute) and node.func.attr in {
            "delete",
            "patch",
            "post",
            "put",
            "request",
        }:
            raise AssertionError(
                f"Unreviewed direct HTTP call in {file}: {node.lineno}"
            )


def test_exchange_code_does_not_reference_private_key_environment_variables():
    for file in PACKAGE.rglob("*.py"):
        text = file.read_text()
        assert "HYPERLIQUID_PRIVATE_KEY" not in text
        assert 'BITUNIX_API_SECRET"' not in text


def test_distribution_contains_independent_entry_points_and_shared_package():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    scripts = project["project"]["scripts"]
    assert scripts["hyperliquid-mcp"] == "exchange_mcp.hyperliquid.app:main"
    assert scripts["bitunix-mcp"] == "exchange_mcp.bitunix.app:main"
    hatch = project["tool"]["hatch"]["build"]
    assert "exchange_mcp" in hatch["targets"]["wheel"]["packages"]
    assert "exchange_mcp" in hatch["targets"]["sdist"]["include"]
    assert any(
        requirement.lower().startswith("keyring>=")
        for requirement in project["project"]["dependencies"]
    )
