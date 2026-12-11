import base64
import json
import urllib.parse

import httpx2
import pytest

from gmail_mcp import gmail, oauth

API_PATH = "/gmail/v1/users/me"
CLIENT = oauth.Client(client_id="cid.apps.googleusercontent.com", client_secret="csecret")
SEND_AS_ROUTE = ("GET", f"{API_PATH}/settings/sendAs")
# What Gmail lists for a mailbox with no other address: its own, with no name of its own.
ONE_ADDRESS = {"sendAs": [{"sendAsEmail": "me@example.com", "isPrimary": True, "isDefault": True}]}


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class FakeGoogle:
    """A MockTransport handler: routes by method and path, records every request."""

    def __init__(self, routes: dict[tuple[str, str], object]):
        self.routes = routes
        self.requests: list[httpx2.Request] = []
        # Gmail writes From on mail made through the API, and the server reads it back for
        # its answer. That read is answered here with `written_from` and kept apart in
        # `read_back`, so `requests` holds what a test set out to look at. None refuses it,
        # and a function is called with the request to answer it or raise.
        self.written_from: object = "me@example.com"
        self.read_back: list[httpx2.Request] = []
        # Each call that writes mail first reads the mailbox's "Send mail as" entries. A test
        # with no route for that read gets a mailbox with its own address alone, and the read
        # is kept apart in `listed`.
        self.listed: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if (
            request.method == "GET"
            and request.url.path.startswith(f"{API_PATH}/messages/")
            and request.url.params.get_list("metadataHeaders") == ["From"]
        ):
            self.read_back.append(request)
            if self.written_from is None:
                return httpx2.Response(500, json={"error": {"message": "no read-back"}})
            if callable(self.written_from):
                return httpx2.Response(200, json=self.written_from(request))
            headers = [{"name": "From", "value": self.written_from}]
            return httpx2.Response(200, json={"payload": {"headers": headers}})
        key = (request.method, request.url.path)
        if key == SEND_AS_ROUTE and key not in self.routes:
            self.listed.append(request)
            return httpx2.Response(200, json=ONE_ADDRESS)
        self.requests.append(request)
        if key not in self.routes:
            return httpx2.Response(404, json={"error": {"message": f"no route {key}"}})
        result = self.routes[key]
        if callable(result):
            result = result(request)
        if isinstance(result, httpx2.Response):
            return result
        return httpx2.Response(200, json=result)

    def form(self, index: int) -> dict[str, str]:
        return dict(urllib.parse.parse_qsl(self.requests[index].content.decode()))

    def json_body(self, index: int) -> dict:
        return json.loads(self.requests[index].content)

    def paths(self) -> list[str]:
        return [f"{r.method} {r.url.path}" for r in self.requests]


class MemoryBackend:
    """Stands in for the Keychain in tests."""

    def __init__(self, items=None):
        self.items = dict(items or {})

    def get_password(self, service_name, username):
        return self.items.get((service_name, username))

    def set_password(self, service_name, username, password):
        self.items[(service_name, username)] = password

    def delete_password(self, service_name, username):
        del self.items[(service_name, username)]


@pytest.fixture(autouse=True)
def no_real_keychain(monkeypatch):
    """Any test that reaches the real keyring fails instead of touching the Keychain."""
    import keyring

    def refuse(*_args, **_kwargs):
        raise AssertionError("test reached the real Keychain")

    for name in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, name, refuse)


TOKEN_ROUTE = ("POST", "/token")


def token_response(_request=None):
    return {
        "access_token": "at-1",
        "expires_in": 3600,
        "token_type": "Bearer",
        "scope": " ".join(oauth.SCOPES),
    }


@pytest.fixture
def make_session():
    def make(routes: dict, alias="work", address="me@example.com", clock=lambda: 1000.0):
        fake = FakeGoogle({TOKEN_ROUTE: token_response, **routes})
        http = httpx2.Client(transport=httpx2.MockTransport(fake))
        fake.waits = []  # the seconds a retry would have slept: no test waits for real
        session = gmail.Session(
            alias, address, CLIENT, "rt-1", http, clock=clock, sleep=fake.waits.append
        )
        return session, fake

    return make


def unreachable(_request):
    raise httpx2.ConnectError("no route to Google")


# Ways the read of the From header Gmail wrote can go wrong: a refusal, no connection, and
# answers that aren't the shape a message has.
FAILED_FROM_READS = [
    None,
    unreachable,
    lambda _request: {"payload": None},
    lambda _request: {"payload": {"headers": None}},
    lambda _request: ["not", "a", "message"],
]
