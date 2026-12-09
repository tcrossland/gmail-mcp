"""Secrets in the macOS Keychain, through `keyring`: the OAuth client and the refresh token.

Each mailbox alias gets three entries under the service name `gmail-mcp`:
`<alias>/client`, `<alias>/refresh-token`, and `<alias>/address`, the address its sign-in
verified.
"""

from types import ModuleType
from typing import Protocol

import keyring

SERVICE = "gmail-mcp"


class Backend(Protocol):
    def get_password(self, service_name: str, username: str) -> str | None: ...
    def set_password(self, service_name: str, username: str, password: str) -> None: ...
    def delete_password(self, service_name: str, username: str) -> None: ...


def _client_key(alias: str) -> str:
    return f"{alias}/client"


def _refresh_key(alias: str) -> str:
    return f"{alias}/refresh-token"


def _address_key(alias: str) -> str:
    return f"{alias}/address"


def load_client(alias: str, backend: Backend | ModuleType = keyring) -> str | None:
    return backend.get_password(SERVICE, _client_key(alias))


def save_client(alias: str, client_json: str, backend: Backend | ModuleType = keyring) -> None:
    backend.set_password(SERVICE, _client_key(alias), client_json)


def load_refresh_token(alias: str, backend: Backend | ModuleType = keyring) -> str | None:
    return backend.get_password(SERVICE, _refresh_key(alias))


def save_refresh_token(alias: str, token: str, backend: Backend | ModuleType = keyring) -> None:
    backend.set_password(SERVICE, _refresh_key(alias), token)


def load_address(alias: str, backend: Backend | ModuleType = keyring) -> str | None:
    return backend.get_password(SERVICE, _address_key(alias))


def save_address(alias: str, address: str, backend: Backend | ModuleType = keyring) -> None:
    backend.set_password(SERVICE, _address_key(alias), address)


def _delete(keys: tuple[str, ...], backend: Backend | ModuleType) -> list[str]:
    deleted = []
    for key in keys:
        if backend.get_password(SERVICE, key) is not None:
            backend.delete_password(SERVICE, key)
            deleted.append(key)
    return deleted


def delete_refresh_token(alias: str, backend: Backend | ModuleType = keyring) -> list[str]:
    """Delete the refresh token and its verified address; return the keys that existed."""
    return _delete((_refresh_key(alias), _address_key(alias)), backend)


def delete_all(alias: str, backend: Backend | ModuleType = keyring) -> list[str]:
    """Delete the refresh token, its address and the client; return the keys that existed."""
    return _delete((_refresh_key(alias), _address_key(alias), _client_key(alias)), backend)
