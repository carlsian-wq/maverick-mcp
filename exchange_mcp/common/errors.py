"""Public-safe exceptions for exchange account reads."""


class ExchangeError(RuntimeError):
    """An expected failure whose message is safe to return to an MCP client."""


class CredentialError(ExchangeError):
    """Credentials are absent or the operating-system credential store failed."""
