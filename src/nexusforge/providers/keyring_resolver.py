"""Resolve API key values from environment, literals, or keyring URIs."""

from __future__ import annotations

from nexusforge.errors import ConfigMissingError, ConfigValidationError

_KEYRING_PREFIX = "keyring:"


def resolve_api_key(uri_or_value: str, env_fallback: str | None = None) -> str:
    """Return the API key string, resolving a keyring:// URI if needed.

    Resolution order:
    1. If *uri_or_value* starts with ``keyring:``, look up via the keyring library.
    2. Otherwise return *uri_or_value* as a literal key value.
    3. If *uri_or_value* is empty and *env_fallback* is provided, return that.

    Args:
        uri_or_value: Literal key, empty string, or ``keyring:<service>:<account>``.
        env_fallback: Optional pre-resolved env var value to use when
            *uri_or_value* is empty.

    Returns:
        The resolved API key string.

    Raises:
        ConfigValidationError: Malformed keyring URI or keyring lookup error.
        ConfigMissingError: Keyring entry not found or no key available.
    """
    if not uri_or_value and env_fallback:
        return env_fallback

    if not uri_or_value.startswith(_KEYRING_PREFIX):
        if not uri_or_value:
            raise ConfigMissingError(
                "API key is empty and no environment variable is set"
            )
        return uri_or_value

    remainder = uri_or_value[len(_KEYRING_PREFIX) :]
    parts = remainder.split(":", 1)
    if len(parts) != 2:
        raise ConfigValidationError(
            f"Invalid keyring URI {uri_or_value!r}. "
            "Expected format: keyring:<service>:<account>"
        )
    service, account = parts

    try:
        import keyring
    except ImportError as exc:
        raise ConfigValidationError(
            "keyring package not available for URI resolution"
        ) from exc

    try:
        value = keyring.get_password(service, account)
    except Exception as exc:
        raise ConfigValidationError(
            f"Keyring lookup failed for {service}:{account}: {exc}"
        ) from exc

    if value is None:
        raise ConfigMissingError(
            f"No keyring entry found for service={service!r} account={account!r}"
        )
    return value
