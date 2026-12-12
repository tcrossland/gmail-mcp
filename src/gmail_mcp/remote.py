"""The MCP server for one mailbox over streamable HTTP, for claude.ai custom connectors.

The endpoint is public, so a bearer token is its only guard. The server holds just the
token's SHA-256 and compares in constant time. `/health` answers without a token and says
nothing about the mailbox.
"""

import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Sequence

from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from . import gmail
from .server import build_server

MCP_PATH = "/mcp"
# The largest request the server reads, checked after the bearer token. The library's default
# is 4 MiB, which base64 attachments of 10 MB together don't fit in.
MAX_REQUEST_BYTES = 16 * 1024 * 1024
HEALTH_PATH = "/health"  # not /healthz: Cloud Run reserves some paths ending in z
SHA256_HEX = re.compile(r"[0-9a-f]{64}")


def token_sha256(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_bearer_token() -> tuple[str, str]:
    """A new random bearer token and its SHA-256, the only form the server stores."""
    token = secrets.token_urlsafe(32)
    return token, token_sha256(token)


def bearer_matches(header: str | None, expected_sha256: str) -> bool:
    scheme, _, token = (header or "").partition(" ")
    if scheme.casefold() != "bearer" or not token.strip():
        return False
    return hmac.compare_digest(token_sha256(token.strip()), expected_sha256)


async def _respond(send: Send, status: int, body: dict, extra: list | None = None) -> None:
    payload = json.dumps(body).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", b"%d" % len(payload))]
    headers += extra or []
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": payload})


def require_bearer(app: ASGIApp, expected_sha256: str) -> ASGIApp:
    """Wrap an ASGI app: `/health` answers 200, every other request needs the bearer token."""

    async def guarded(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":  # start-up and shutdown, needed by the session manager
            await app(scope, receive, send)
            return
        if scope["type"] == "websocket":  # closing before accepting refuses it with 403
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            return
        if scope["path"] == HEALTH_PATH:
            await _respond(send, 200, {"status": "ok"})
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if not bearer_matches(headers.get("authorization"), expected_sha256):
            await _respond(send, 401, {"error": "unauthorized"}, [(b"www-authenticate", b"Bearer")])
            return
        await app(scope, receive, send)

    return guarded


def build_http_app(
    session: gmail.Session,
    *,
    public_hosts: Sequence[str],
    expected_sha256: str,
    manage: bool = False,
    send: bool = False,
    filters: bool = False,
) -> ASGIApp:
    """The mailbox's tools at `/mcp`, behind the bearer check, answering only `public_hosts`.

    A Cloud Run service has two URLs, so the server may need to answer to both host names.
    """
    if not public_hosts:
        raise ValueError("at least one public host is needed")
    if not SHA256_HEX.fullmatch(expected_sha256):
        raise ValueError("the bearer token's SHA-256 must be 64 lower-case hex characters")
    app = build_server(session, manage, send, filters=filters).streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=list(public_hosts),
            allowed_origins=[f"https://{host}" for host in public_hosts],
        ),
        host=public_hosts[0],
        max_request_body_size=MAX_REQUEST_BYTES,
    )
    return require_bearer(app, expected_sha256)
