import json

import pytest
from conftest import API_PATH
from starlette.testclient import TestClient

from gmail_mcp import cli, remote, store

TOKEN = "correct-horse-battery-staple"
HOST = "mail.example.run.app"
OTHER_HOST = "mail-abc123.a.run.app"
MCP_HEADERS = {
    "accept": "application/json, text/event-stream",
    "content-type": "application/json",
    "mcp-protocol-version": "2025-11-25",
}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}


def call_tool(name: str, arguments: dict) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


@pytest.fixture
def client(make_session):
    def make(routes=None):
        session, fake = make_session(routes or {}, alias="work")
        app = remote.build_http_app(
            session, public_hosts=[HOST, OTHER_HOST], expected_sha256=remote.token_sha256(TOKEN)
        )
        return TestClient(app, base_url=f"https://{HOST}"), fake

    return make


def post(test_client, body, token=TOKEN, **headers):
    sent = {**MCP_HEADERS, **headers}
    if token is not None:
        sent["authorization"] = f"Bearer {token}"
    return test_client.post("/mcp", json=body, headers=sent)


@pytest.mark.parametrize("token", [None, "wrong", ""])
def test_request_without_the_right_token_is_refused_before_any_gmail_call(client, token):
    test_client, fake = client()
    with test_client:
        response = post(test_client, call_tool("list_labels", {}), token=token)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert "work" not in response.text
    assert fake.requests == []


def test_other_auth_schemes_are_refused(client):
    test_client, _ = client()
    with test_client:
        response = test_client.post(
            "/mcp", json=INITIALIZE, headers={**MCP_HEADERS, "authorization": f"Basic {TOKEN}"}
        )
    assert response.status_code == 401


def test_request_for_another_host_is_refused(client):
    test_client, _ = client()
    with test_client:
        response = post(test_client, INITIALIZE, host="attacker.example")
    assert response.status_code == 421


def test_health_check_answers_without_a_token_and_names_no_mailbox(client):
    test_client, fake = client()
    with test_client:
        response = test_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert fake.requests == []


def test_right_token_reaches_the_tools_and_results_name_the_mailbox(client):
    test_client, _ = client({("GET", f"{API_PATH}/threads"): {}})
    with test_client:
        assert post(test_client, INITIALIZE).status_code == 200
        tools = post(test_client, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        result = post(test_client, call_tool("search_threads", {"query": "x"}))
    assert tools.status_code == 200
    names = {tool["name"] for tool in tools.json()["result"]["tools"]}
    assert "search_threads" in names and "send_message" not in names
    assert result.status_code == 200
    payload = json.loads(result.json()["result"]["content"][0]["text"])
    assert payload["mailbox"] == "work"


def test_bad_token_hash_is_refused_at_start(make_session):
    session, _ = make_session({})
    with pytest.raises(ValueError, match="SHA-256"):
        remote.build_http_app(session, public_hosts=[HOST], expected_sha256="not-a-hash")


def test_new_bearer_token_matches_its_hash_and_is_long():
    token, digest = remote.new_bearer_token()
    assert len(token) >= 43
    assert remote.bearer_matches(f"Bearer {token}", digest)
    assert not remote.bearer_matches(f"Bearer {token}x", digest)


def test_secret_files_supply_the_entries_and_refuse_writes(tmp_path):
    for name, value in {"client": "{}", "refresh-token": "rt", "address": "me@example.com"}.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "value").write_text(value + "\n")
    backend = store.SecretFileBackend(tmp_path)
    assert store.load_client("work", backend) == "{}"
    assert store.load_refresh_token("work", backend) == "rt"
    assert store.load_address("work", backend) == "me@example.com"
    with pytest.raises(PermissionError):
        store.save_refresh_token("work", "other", backend)
    with pytest.raises(PermissionError):
        store.delete_refresh_token("work", backend)


def test_missing_secret_file_reads_as_absent(tmp_path):
    assert store.load_refresh_token("work", store.SecretFileBackend(tmp_path)) is None


def test_bearer_hash_comes_from_the_environment_first_then_the_secret_file(tmp_path):
    (tmp_path / "bearer-sha256").mkdir()
    (tmp_path / "bearer-sha256" / "value").write_text("AB" * 32 + "\n")
    assert cli.bearer_sha256(str(tmp_path), {}) == "ab" * 32
    assert cli.bearer_sha256(str(tmp_path), {"GMAIL_MCP_TOKEN_SHA256": "cd" * 32}) == "cd" * 32
    assert cli.bearer_sha256(None, {}) == ""


def test_serve_http_takes_its_settings_from_the_environment(monkeypatch):
    monkeypatch.setenv("GMAIL_MCP_ALIAS", "work")
    monkeypatch.setenv("GMAIL_MCP_EMAIL", "me@example.com")
    monkeypatch.setenv("GMAIL_MCP_PUBLIC_HOST", HOST)
    monkeypatch.setenv("GMAIL_MCP_SECRETS_DIR", "/secrets")
    args = cli.parser().parse_args(["serve-http", "--port", "9000"])
    assert (args.alias, args.email, args.public_host) == ("work", "me@example.com", HOST)
    assert args.secrets_dir == "/secrets"
    assert args.fn is cli.cmd_serve_http


def test_serve_http_rejects_a_bad_alias_from_the_environment(monkeypatch):
    monkeypatch.setenv("GMAIL_MCP_ALIAS", "Bad Alias")
    with pytest.raises(SystemExit):
        cli.parser().parse_args(["serve-http", "--email", "a@example.com", "--public-host", HOST])


def test_only_http_and_lifespan_reach_the_wrapped_app():
    import asyncio

    reached, sent = [], []

    async def inner(scope, receive, send):
        reached.append(scope["type"])

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    guarded = remote.require_bearer(inner, remote.token_sha256(TOKEN))
    auth = [(b"authorization", f"Bearer {TOKEN}".encode())]
    for scope in (
        {"type": "websocket", "path": "/mcp", "headers": auth},
        {"type": "something-else", "path": "/mcp", "headers": auth},
        {"type": "lifespan"},
    ):
        asyncio.run(guarded(scope, receive, send))
    assert reached == ["lifespan"]
    assert sent == [{"type": "websocket.close", "code": 1008}]


def test_a_bad_port_variable_breaks_only_serve_http(monkeypatch):
    monkeypatch.setenv("PORT", "not-a-port")
    assert cli.parser().parse_args(["status", "--alias", "work", "--email", "a@example.com"])
    with pytest.raises(SystemExit):
        cli.parser().parse_args(
            ["serve-http", "--alias", "work", "--email", "a@example.com", "--public-host", HOST]
        )


def test_every_public_host_is_answered(client):
    test_client, _ = client()
    with test_client:
        response = post(test_client, INITIALIZE, host=OTHER_HOST)
    assert response.status_code == 200


def test_public_hosts_split_on_commas_and_spaces():
    assert cli.public_hosts("a.run.app b.run.app,c.run.app, ") == [
        "a.run.app",
        "b.run.app",
        "c.run.app",
    ]


def test_no_public_host_is_refused(make_session):
    session, _ = make_session({}, alias="work")
    with pytest.raises(ValueError):
        remote.build_http_app(session, public_hosts=[], expected_sha256="ab" * 32)


def test_a_call_carrying_ten_megabytes_of_base64_is_read(client):
    test_client, _ = client()
    padding = "A" * 14_000_000  # 10 MB of file is about 13.4 MB of base64
    with test_client:
        response = post(test_client, call_tool("list_accounts", {}) | {"padding": padding})

    assert response.status_code != 413


def test_a_request_past_the_limit_is_refused_unread(client):
    test_client, _ = client()
    with test_client:
        response = post(
            test_client,
            call_tool("list_accounts", {}) | {"padding": "A" * remote.MAX_REQUEST_BYTES},
        )

    assert response.status_code == 413
