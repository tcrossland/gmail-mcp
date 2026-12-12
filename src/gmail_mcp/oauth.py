"""OAuth 2.0 for an installed app against Google: PKCE, state and a loopback redirect.

Everything here is a pure function of its inputs except the three calls that take an HTTP
client. The loopback listener and the browser live in `cli`.
"""

import base64
import hashlib
import itertools
import json
import secrets
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx2

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"  # noqa: S105 - a URL, not a secret
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"

SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
)
# Asked for only when the owner signs a mailbox in with --manage: labels, Trash and Spam.
MANAGE_SCOPE = "https://www.googleapis.com/auth/gmail.modify"


# Asked for only when the owner signs a mailbox in with --send. gmail.compose can already
# send, so this adds no power to the grant: it is the mark that the owner chose sending.
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


# Asked for only when the owner signs a mailbox in with --filters: making and deleting
# filters. It also reaches other settings, such as the auto-reply, which no tool uses. See
# ADR 0009.
FILTERS_SCOPE = "https://www.googleapis.com/auth/gmail.settings.basic"


def scopes(manage: bool = False, send: bool = False, filters: bool = False) -> tuple[str, ...]:
    """The scopes a sign-in asks for, and the only ones its grant may hold."""
    return (
        *SCOPES,
        *((MANAGE_SCOPE,) if manage else ()),
        *((SEND_SCOPE,) if send else ()),
        *((FILTERS_SCOPE,) if filters else ()),
    )


@dataclass(frozen=True)
class Capabilities:
    """What the owner chose for a mailbox at sign-in, beyond reading and drafting."""

    manage: bool = False
    send: bool = False
    filters: bool = False


def capabilities(granted: str) -> Capabilities | None:
    """What a grant's space-separated scopes allow, or None when they aren't exactly the
    scopes of one of the eight sign-ins."""
    held = set(granted.split())
    for manage, send, filters in itertools.product((False, True), repeat=3):
        if held == set(scopes(manage, send, filters)):
            return Capabilities(manage=manage, send=send, filters=filters)
    return None


class AuthError(Exception):
    """Sign-in or token exchange failed; the message says why."""


@dataclass(frozen=True)
class Client:
    client_id: str
    client_secret: str = field(repr=False)


@dataclass(frozen=True)
class AuthRequest:
    url: str
    state: str
    code_verifier: str = field(repr=False)
    redirect_uri: str


@dataclass(frozen=True)
class AccessToken:
    token: str = field(repr=False)
    expires_at: float
    scope: str = ""


def parse_client_json(text: str) -> Client:
    """Read the JSON file Google offers when a Desktop app client is created."""
    try:
        data = json.loads(text)
    except ValueError:
        raise AuthError("client file isn't JSON") from None
    section = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(section, dict):
        raise AuthError('client file has no "installed" section: create a Desktop app client')
    try:
        return Client(client_id=section["client_id"], client_secret=section["client_secret"])
    except KeyError as missing:
        raise AuthError(f"client file has no {missing}") from None


def client_to_json(client: Client) -> str:
    return json.dumps({"client_id": client.client_id, "client_secret": client.client_secret})


def client_from_json(text: str) -> Client:
    data = json.loads(text)
    return Client(client_id=data["client_id"], client_secret=data["client_secret"])


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def new_auth_request(
    client: Client,
    redirect_uri: str,
    login_hint: str,
    token: Callable[[int], str] = secrets.token_urlsafe,
    *,
    manage: bool = False,
    send: bool = False,
    filters: bool = False,
) -> AuthRequest:
    """Build the consent URL with a fresh state and PKCE (S256) verifier."""
    state = token(32)
    verifier = token(64)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    params = {
        "client_id": client.client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes(manage, send, filters)),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "login_hint": login_hint,
        "prompt": "consent",
        "access_type": "offline",
    }
    url = f"{AUTH_ENDPOINT}?{urllib.parse.urlencode(params)}"
    return AuthRequest(url=url, state=state, code_verifier=verifier, redirect_uri=redirect_uri)


def code_from_callback(query: str, expected_state: str) -> str:
    """Return the authorisation code from the redirect's query string, after checking state."""
    params = urllib.parse.parse_qs(query)
    if "error" in params:
        raise AuthError(f"Google refused the sign-in: {params['error'][0]}")
    state = params.get("state", [""])[0]
    if not secrets.compare_digest(state.encode(), expected_state.encode()):
        raise AuthError("state mismatch: ignoring a redirect this sign-in didn't start")
    code = params.get("code", [""])[0]
    if not code:
        raise AuthError("redirect carried no authorisation code")
    return code


def check_granted_scopes(
    granted: str, manage: bool = False, send: bool = False, filters: bool = False
) -> None:
    """Refuse a grant that lacks a scope (Google's consent screen lets each be unticked) or
    carries any scope beyond those this sign-in asked for."""
    wanted = set(scopes(manage, send, filters))
    granted_set = set(granted.split())
    missing = wanted - granted_set
    if missing:
        raise AuthError(
            "sign-in didn't grant " + ", ".join(sorted(missing)) + "; tick every box on Google's "
            "consent screen and sign in again"
        )
    extra = granted_set - wanted
    if extra:
        raise AuthError(
            "sign-in granted scopes this server must not hold: " + ", ".join(sorted(extra))
        )


def _post_token(http: httpx2.Client, data: dict[str, str]) -> dict:
    response = http.post(TOKEN_ENDPOINT, data=data)
    if response.status_code != 200:
        try:
            detail = response.json().get("error", response.status_code)
        except ValueError:
            detail = response.status_code
        if detail == "invalid_grant" and data.get("grant_type") == "refresh_token":
            raise AuthError(
                "Google refused this mailbox's token (invalid_grant): it has expired or been "
                "revoked. Sign in again: `gmail-mcp login --relink` for a mailbox in the "
                "Keychain, `gmail-mcp remote link --relink` for a deployed one. See "
                '"Signing in again" in docs/remote.md'
            )
        raise AuthError(f"token endpoint refused the request: {detail}")
    try:
        body = response.json()
        body["access_token"]
    except ValueError, KeyError, TypeError:
        raise AuthError("token endpoint returned no access token") from None
    return body


@dataclass(frozen=True)
class Grant:
    refresh_token: str = field(repr=False)
    access: AccessToken
    scope: str


def exchange_code(
    http: httpx2.Client, client: Client, request: AuthRequest, code: str, now: float
) -> Grant:
    """Swap the code for a grant. The caller checks its scopes and account."""
    body = _post_token(
        http,
        {
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "code": code,
            "code_verifier": request.code_verifier,
            "grant_type": "authorization_code",
            "redirect_uri": request.redirect_uri,
        },
    )
    refresh = body.get("refresh_token")
    if not refresh:
        raise AuthError("Google returned no refresh token")
    access = AccessToken(body["access_token"], now + float(body.get("expires_in", 0)))
    return Grant(refresh, access, body.get("scope", ""))


def refresh_access_token(
    http: httpx2.Client, client: Client, refresh_token: str, now: float
) -> AccessToken:
    body = _post_token(
        http,
        {
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
    )
    scope = body.get("scope", "")
    return AccessToken(
        body["access_token"],
        now + float(body.get("expires_in", 0)),
        scope if isinstance(scope, str) else "",
    )


def revoke(http: httpx2.Client, token: str) -> bool:
    """Revoke a token at Google. True when Google confirmed it; False on any failure."""
    try:
        response = http.post(REVOKE_ENDPOINT, data={"token": token})
    except httpx2.HTTPError:
        return False
    return response.status_code == 200


def is_fresh(token: AccessToken | None, now: float, margin: float = 60.0) -> bool:
    return token is not None and token.expires_at - margin > now


def wall_clock() -> float:
    """Seconds since the epoch; token expiry times are compared against this."""
    return time.time()
