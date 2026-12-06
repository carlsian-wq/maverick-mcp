import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "configure_exchange_credentials",
    ROOT / "scripts" / "configure_exchange_credentials.py",
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

ADDRESS = "0x" + "a" * 40
KEY = "dummy-bitunix-key"
SECRET = "dummy-bitunix-secret"


def source_file(tmp_path):
    path = tmp_path / "source.env"
    path.write_text(
        f"BITUNIX_API_KEY={KEY}\n"
        f"BITUNIX_API_SECRET='{SECRET}'\n"
        f"HYPERLIQUID_ADDRESS={ADDRESS}\n"
        "HYPERLIQUID_PRIVATE_KEY=must-not-be-read-or-copied\n"
        "UNRELATED_SECRET=also-not-read\n"
    )
    return path


class FakeStore:
    def __init__(self):
        self.values = {}

    def set_password(self, service, account, value):
        self.values[(service, account)] = value

    def get_password(self, service, account):
        return self.values.get((service, account))


def test_selected_reader_never_parses_unrelated_secret_lines(tmp_path):
    values = MODULE.read_selected_env(source_file(tmp_path))
    assert set(values) == MODULE.SOURCE_KEYS
    assert "must-not-be-read-or-copied" not in str(values)
    assert "also-not-read" not in str(values)


def test_dry_run_prints_no_values_and_writes_nothing(tmp_path, capsys):
    destination = tmp_path / "destination.env"
    MODULE.main(
        ["--source", str(source_file(tmp_path)), "--env-file", str(destination)]
    )
    output = capsys.readouterr().out
    assert "Dry run passed" in output
    assert KEY not in output
    assert SECRET not in output
    assert ADDRESS not in output
    assert not destination.exists()


def test_apply_uses_only_credential_store_and_public_env_values(
    tmp_path, monkeypatch, capsys
):
    destination = tmp_path / "destination.env"
    store = FakeStore()
    monkeypatch.setattr(MODULE, "KeyringStore", lambda: store)
    MODULE.main(
        [
            "--source",
            str(source_file(tmp_path)),
            "--env-file",
            str(destination),
            "--apply",
        ]
    )
    output = capsys.readouterr().out
    env_text = destination.read_text()
    assert set(store.values) == {
        (MODULE.BITUNIX_SERVICE, MODULE.BITUNIX_API_KEY_ACCOUNT),
        (MODULE.BITUNIX_SERVICE, MODULE.BITUNIX_API_SECRET_ACCOUNT),
    }
    assert KEY not in output and KEY not in env_text
    assert SECRET not in output and SECRET not in env_text
    assert ADDRESS not in output
    assert f"HYPERLIQUID_ADDRESS={ADDRESS}" in env_text
    assert "HYPERLIQUID_PRIVATE_KEY" not in env_text
