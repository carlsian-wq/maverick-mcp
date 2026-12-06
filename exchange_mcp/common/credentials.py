"""Lazy operating-system credential storage; never logs or returns secrets."""

from typing import Protocol

from exchange_mcp.common.errors import CredentialError

BITUNIX_SERVICE = "MaverickMCP.Bitunix"
BITUNIX_API_KEY_ACCOUNT = "api-key"
BITUNIX_API_SECRET_ACCOUNT = "api-secret"
_SETUP_COMMAND = "uv run python scripts/configure_exchange_credentials.py"


class CredentialStore(Protocol):
    def get_password(self, service: str, account: str) -> str | None: ...


class KeyringStore:
    """Resolve the platform backend only when a credential is requested."""

    @staticmethod
    def _keyring():
        try:
            import keyring
        except ImportError:
            raise CredentialError(
                "The keyring package is required for exchange credentials. "
                "Run 'uv sync' in the maverick-mcp checkout."
            ) from None
        return keyring

    def get_password(self, service: str, account: str) -> str | None:
        try:
            return self._keyring().get_password(service, account)
        except Exception as exc:
            raise CredentialError(
                "Windows Credential Manager could not be read "
                f"({type(exc).__name__}). Unlock the Windows session and try again."
            ) from None

    def set_password(self, service: str, account: str, value: str) -> None:
        try:
            self._keyring().set_password(service, account, value)
        except Exception as exc:
            raise CredentialError(
                "Windows Credential Manager could not be updated "
                f"({type(exc).__name__}). No credential value was printed."
            ) from None


def bitunix_credentials(store: CredentialStore | None = None) -> tuple[str, str]:
    store = store or KeyringStore()
    try:
        api_key = (
            store.get_password(BITUNIX_SERVICE, BITUNIX_API_KEY_ACCOUNT) or ""
        ).strip()
        api_secret = (
            store.get_password(BITUNIX_SERVICE, BITUNIX_API_SECRET_ACCOUNT) or ""
        ).strip()
    except CredentialError:
        raise
    except Exception as exc:
        raise CredentialError(
            f"Credential storage failed ({type(exc).__name__})."
        ) from None
    if not api_key or not api_secret:
        raise CredentialError(
            "Bitunix API credentials are missing from Windows Credential Manager. "
            f"Run '{_SETUP_COMMAND}' to import them without printing their values."
        )
    return api_key, api_secret


def redact(text: str, secrets: tuple[str, ...]) -> str:
    result = text
    for secret in secrets:
        if secret:
            result = result.replace(secret, "[redacted]")
    return result[:300]
