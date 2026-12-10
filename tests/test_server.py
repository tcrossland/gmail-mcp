import json

import anyio
import httpx2
import pytest
from conftest import API_PATH, TOKEN_ROUTE

from gmail_mcp import oauth, server

FORBIDDEN = (
    "send",
    "delete",
    "trash",
    "label_message",
    "modify",
    "archive",
    "mark",
    "forward",
    "unsubscribe",
    "link",
    "auth",
    "login",
)


def tool_names(mcp_server) -> list[str]:
    return [t.name for t in anyio.run(mcp_server.list_tools)]


def call(mcp_server, name, arguments):
    result = anyio.run(mcp_server.call_tool, name, arguments)
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def test_registers_exactly_the_read_and_draft_tools(make_session):
    session, _ = make_session({})
    names = tool_names(server.build_server(session))

    assert sorted(names) == sorted(server.TOOL_NAMES)
    assert not [n for n in names if any(word in n for word in FORBIDDEN)]


@pytest.mark.parametrize(
    ("tool", "arguments", "routes"),
    [
        ("list_accounts", {}, {}),
        ("list_labels", {}, {("GET", f"{API_PATH}/labels"): {"labels": []}}),
        ("search_threads", {"query": "x"}, {("GET", f"{API_PATH}/threads"): {}}),
        (
            "get_message",
            {"message_id": "m1"},
            {("GET", f"{API_PATH}/messages/m1"): {"id": "m1", "payload": {}}},
        ),
        (
            "get_thread",
            {"thread_id": "t1"},
            {("GET", f"{API_PATH}/threads/t1"): {"id": "t1", "messages": []}},
        ),
        ("list_drafts", {}, {("GET", f"{API_PATH}/drafts"): {}}),
        (
            "get_draft",
            {"draft_id": "d1"},
            {("GET", f"{API_PATH}/drafts/d1"): {"id": "d1", "message": {"payload": {}}}},
        ),
        (
            "create_draft",
            {"to": ["a@example.org"], "body": "hi"},
            {("POST", f"{API_PATH}/drafts"): {"id": "d1", "message": {}}},
        ),
    ],
)
def test_every_result_names_its_mailbox(make_session, tool, arguments, routes):
    session, _ = make_session(routes, alias="work", address="me@example.com")

    result = call(server.build_server(session), tool, arguments)

    assert result["mailbox"] == "work"
    assert result["address"] == "me@example.com"


def test_api_failure_becomes_a_tool_error_naming_the_mailbox(make_session):
    from mcp.server.mcpserver.exceptions import ToolError

    session, _ = make_session({}, alias="work")
    with pytest.raises(ToolError, match=r"\[work\]"):
        anyio.run(server.build_server(session).call_tool, "get_message", {"message_id": "zz"})


READ_ONLY = {
    "list_accounts": True,
    "search_threads": True,
    "get_thread": True,
    "get_message": True,
    "list_labels": True,
    "list_drafts": True,
    "get_draft": True,
    "create_draft": False,
    "download_attachment": True,
}


FILE = {
    "partId": "1",
    "filename": "a.pdf",
    "mimeType": "application/pdf",
    "body": {"size": 1, "attachmentId": "att"},
}


def test_read_only_hints_mark_every_tool_but_create_draft(make_session):
    session, _ = make_session({})
    tools = anyio.run(server.build_server(session).list_tools)

    assert {t.name: t.annotations.read_only_hint for t in tools} == READ_ONLY


def test_every_tool_only_reads_or_creates_a_draft(make_session):
    session, fake = make_session(
        {
            ("GET", f"{API_PATH}/labels"): {"labels": []},
            ("GET", f"{API_PATH}/threads"): {"threads": [{"id": "t1"}]},
            ("GET", f"{API_PATH}/threads/t1"): {"id": "t1", "messages": []},
            ("GET", f"{API_PATH}/messages/m1"): {"id": "m1", "threadId": "t1", "payload": {}},
            ("GET", f"{API_PATH}/drafts"): {"drafts": [{"id": "d1"}]},
            ("GET", f"{API_PATH}/drafts/d1"): {"id": "d1", "message": {"payload": {}}},
            ("POST", f"{API_PATH}/drafts"): {"id": "d2", "message": {}},
            ("GET", f"{API_PATH}/messages/m2"): {"id": "m2", "payload": {"parts": [FILE]}},
            ("GET", f"{API_PATH}/messages/m2/attachments/att"): {"size": 1, "data": "eA"},
        }
    )
    mcp_server = server.build_server(session)
    calls = {
        "list_accounts": {},
        "search_threads": {"query": "x"},
        "get_thread": {"thread_id": "t1"},
        "get_message": {"message_id": "m1"},
        "list_labels": {},
        "list_drafts": {},
        "get_draft": {"draft_id": "d1"},
        "create_draft": {"to": ["a@example.org"], "body": "hi", "reply_to_message_id": "m1"},
        "download_attachment": {"message_id": "m2", "part_id": "1"},
    }
    assert sorted(calls) == sorted(server.TOOL_NAMES)
    for name, arguments in calls.items():
        call(mcp_server, name, arguments)

    api_calls = [p for p in fake.paths() if API_PATH in p]
    assert api_calls
    assert all(p.startswith("GET ") or p == f"POST {API_PATH}/drafts" for p in api_calls)


def test_network_failure_becomes_a_tool_error_naming_the_mailbox(make_session):
    import httpx2
    from mcp.server.mcpserver.exceptions import ToolError

    def down(request):
        raise httpx2.ConnectError("down", request=request)

    session, _ = make_session({("GET", f"{API_PATH}/labels"): down}, alias="work")
    with pytest.raises(ToolError, match=r"\[work\] network error: ConnectError"):
        anyio.run(server.build_server(session).call_tool, "list_labels", {})


def test_unencodable_draft_body_becomes_a_tool_error_naming_the_mailbox(make_session):
    from mcp.server.mcpserver.exceptions import ToolError

    session, fake = make_session({}, alias="work")
    with pytest.raises(ToolError, match=r"\[work\] unexpected error: UnicodeEncodeError"):
        anyio.run(
            server.build_server(session).call_tool,
            "create_draft",
            {"to": ["b@example.com"], "body": "x\udcff"},
        )
    assert f"POST {API_PATH}/drafts" not in fake.paths()


def test_malformed_api_response_becomes_a_tool_error_naming_the_mailbox(make_session):
    from mcp.server.mcpserver.exceptions import ToolError

    session, _ = make_session(
        {("GET", f"{API_PATH}/labels"): {"labels": [{"name": "x"}]}}, alias="work"
    )
    with pytest.raises(ToolError, match=r"\[work\] unexpected error: KeyError"):
        anyio.run(server.build_server(session).call_tool, "list_labels", {})


def sent_message(fake):
    import base64
    import email
    import email.policy

    raw = fake.json_body(len(fake.requests) - 1)["message"]["raw"]
    return email.message_from_bytes(
        base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)), policy=email.policy.default
    )


def test_create_draft_takes_one_address_as_a_string(make_session):
    session, fake = make_session({("POST", f"{API_PATH}/drafts"): {"id": "d1", "message": {}}})
    result = call(
        server.build_server(session),
        "create_draft",
        {"to": "a@example.org", "cc": '"Smith, Jo" <jo@example.org>', "body": "hi"},
    )

    message = sent_message(fake)
    assert message["To"] == "a@example.org"
    assert message["Cc"] == '"Smith, Jo" <jo@example.org>'
    assert result["draft_id"] == "d1"


def test_create_draft_still_takes_lists(make_session):
    session, fake = make_session({("POST", f"{API_PATH}/drafts"): {"id": "d1", "message": {}}})
    call(
        server.build_server(session),
        "create_draft",
        {"to": ["a@example.org", "b@example.org"], "bcc": ["c@example.org"], "body": "hi"},
    )

    message = sent_message(fake)
    assert message["To"] == "a@example.org, b@example.org"
    assert message["Bcc"] == "c@example.org"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ()),
        ("a@example.org", ("a@example.org",)),
        (["a@example.org", "b@example.org"], ("a@example.org", "b@example.org")),
        ([], ()),
    ],
)
def test_addresses_never_splits_a_string_into_characters(value, expected):
    assert server.addresses(value) == expected


def test_an_unexpected_error_is_logged_with_where_it_failed_but_not_its_message(
    make_session, caplog
):
    from mcp.server.mcpserver.exceptions import ToolError

    # A label without a name: a KeyError inside list_labels, whose message would be 'name'.
    session, _ = make_session({("GET", f"{API_PATH}/labels"): {"labels": [{"id": "secret-id"}]}})
    with pytest.raises(ToolError, match=r"\[work\] unexpected error: KeyError"):
        anyio.run(server.build_server(session).call_tool, "list_labels", {})

    logged = caplog.text
    assert "[work] unexpected KeyError in list_labels" in logged
    assert "gmail.py" in logged
    assert "secret-id" not in logged


MODIFY = "https://www.googleapis.com/auth/gmail.modify"
SEND = "https://www.googleapis.com/auth/gmail.send"
NOTHING = oauth.Capabilities()


def granted(scope):
    body = {"access_token": "at-1", "expires_in": 3600}
    return {TOKEN_ROUTE: body if scope is None else {**body, "scope": scope}}


@pytest.mark.parametrize(
    ("routes", "expected"),
    [
        (granted(" ".join(oauth.SCOPES)), NOTHING),
        (granted(" ".join((*oauth.SCOPES, MODIFY))), oauth.Capabilities(manage=True)),
        (granted(" ".join((*oauth.SCOPES, SEND))), oauth.Capabilities(send=True)),
        (
            granted(" ".join((*oauth.SCOPES, MODIFY, SEND))),
            oauth.Capabilities(manage=True, send=True),
        ),
        (granted(" ".join((*oauth.SCOPES, MODIFY, "https://mail.google.com/"))), NOTHING),
        (granted(" ".join((*oauth.SCOPES, SEND, "https://mail.google.com/"))), NOTHING),
        (granted(SEND), NOTHING),
        (granted(None), NOTHING),
        ({TOKEN_ROUTE: httpx2.Response(400, json={"error": "invalid_grant"})}, NOTHING),
    ],
)
def test_the_mailbox_may_do_only_what_exactly_its_grant_says(make_session, routes, expected):
    session, _ = make_session(routes)
    assert server.grant_capabilities(session) == expected


def test_an_unreachable_google_at_start_up_means_read_and_draft_only(make_session):
    def down(_request):
        raise httpx2.ConnectError("no route")

    session, _ = make_session({TOKEN_ROUTE: down})
    assert server.grant_capabilities(session) == NOTHING


def test_a_server_says_whether_its_mailbox_can_change_mail(make_session):
    session, _ = make_session({})
    plain = server.build_server(session)
    assert "cannot send mail" in plain.instructions
    assert "cannot delete or label" in plain.instructions
    assert call(plain, "list_accounts", {})["accounts"][0]["can_change_mail"] is False

    managing = server.build_server(session, manage=True)
    assert "cannot send mail" in managing.instructions
    assert "cannot delete or label" not in managing.instructions
    assert call(managing, "list_accounts", {})["accounts"][0]["can_change_mail"] is True


def test_a_server_says_how_to_show_a_link_to_gmail(make_session):
    session, _ = make_session({})
    for made in (
        server.build_server(session),
        server.build_server(session, manage=True, send=True),
    ):
        assert "view_url" in made.instructions
        assert "titled with the subject" in made.instructions


def test_a_server_says_whether_its_mailbox_can_send(make_session):
    session, _ = make_session({})
    for made in (server.build_server(session), server.build_server(session, manage=True)):
        assert "cannot send" in made.instructions
        assert call(made, "list_accounts", {})["accounts"][0]["can_send"] is False

    sending = server.build_server(session, send=True)
    assert "cannot send" not in sending.instructions
    assert "can send" in sending.instructions
    assert "cannot delete or label" in sending.instructions
    account = call(sending, "list_accounts", {})["accounts"][0]
    assert (account["can_send"], account["can_change_mail"]) == (True, False)


def test_a_refresh_answer_that_makes_no_sense_means_read_and_draft_only(make_session):
    body = {"access_token": "at-1", "expires_in": "soon", "scope": ["a", "b"]}
    session, _ = make_session({TOKEN_ROUTE: body})
    assert server.grant_capabilities(session) == NOTHING


THREE = " ".join((*oauth.SCOPES, MODIFY))


def serving(monkeypatch, scope, routes=None):
    """Stand-ins for the Keychain, Google and the transports, so a serve command can run.
    Returns the list the servers it builds are added to."""
    import keyring
    from conftest import CLIENT, FakeGoogle, MemoryBackend

    from gmail_mcp import remote

    backend = MemoryBackend(
        {
            ("gmail-mcp", "work/refresh-token"): "rt",
            ("gmail-mcp", "work/client"): oauth.client_to_json(CLIENT),
            ("gmail-mcp", "work/address"): "me@example.com",
        }
    )
    monkeypatch.setattr(keyring, "get_password", backend.get_password)
    token = {"access_token": "at", "expires_in": 3600, "scope": scope}
    fake = FakeGoogle({TOKEN_ROUTE: token, **(routes or {})})
    real_client = httpx2.Client
    monkeypatch.setattr(
        httpx2, "Client", lambda **_: real_client(transport=httpx2.MockTransport(fake))
    )
    built = []
    real_build = server.build_server

    def spy(session, manage=False, send=False):
        made = real_build(session, manage, send)
        monkeypatch.setattr(made, "run", lambda *_a, **_k: None)
        built.append(made)
        return made

    monkeypatch.setattr(server, "build_server", spy)
    monkeypatch.setattr(remote, "build_server", spy)
    return built


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        (" ".join(oauth.SCOPES), server.TOOL_NAMES),
        (THREE, server.TOOL_NAMES + server.MANAGE_TOOL_NAMES),
        (" ".join((*oauth.SCOPES, SEND)), server.TOOL_NAMES + server.SEND_TOOL_NAMES),
        (
            " ".join((THREE, SEND)),
            server.TOOL_NAMES + server.MANAGE_TOOL_NAMES + server.SEND_TOOL_NAMES,
        ),
        (" ".join((THREE, SEND, "https://mail.google.com/")), server.TOOL_NAMES),
    ],
)
def test_serve_offers_the_tools_the_grant_allows(monkeypatch, scope, expected):
    from gmail_mcp import cli

    built = serving(monkeypatch, scope)
    cli.main(["serve", "--alias", "work", "--email", "me@example.com"])

    assert sorted(tool_names(built[0])) == sorted(expected)


@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        (" ".join(oauth.SCOPES), server.TOOL_NAMES),
        (THREE, server.TOOL_NAMES + server.MANAGE_TOOL_NAMES),
        (" ".join((*oauth.SCOPES, SEND)), server.TOOL_NAMES + server.SEND_TOOL_NAMES),
        (
            " ".join((THREE, SEND)),
            server.TOOL_NAMES + server.MANAGE_TOOL_NAMES + server.SEND_TOOL_NAMES,
        ),
        (" ".join((THREE, SEND, "https://mail.google.com/")), server.TOOL_NAMES),
    ],
)
def test_serve_http_offers_the_tools_the_grant_allows(monkeypatch, scope, expected):
    import uvicorn

    from gmail_mcp import cli

    built = serving(monkeypatch, scope)
    monkeypatch.setattr(uvicorn, "run", lambda *_a, **_k: None)
    monkeypatch.setenv("GMAIL_MCP_TOKEN_SHA256", "ab" * 32)
    monkeypatch.delenv("GMAIL_MCP_SECRETS_DIR", raising=False)
    cli.main(
        ["serve-http", "--alias", "work", "--email", "me@example.com", "--public-host", "h.example"]
    )

    assert sorted(tool_names(built[0])) == sorted(expected)


SEND_AS = ("GET", "/gmail/v1/users/me/settings/sendAs")
NAMED = {SEND_AS: {"sendAs": [{"sendAsEmail": "me@example.com", "displayName": "Ada Example"}]}}


def test_a_named_session_carries_the_name_gmail_holds(make_session):
    session, _ = make_session(NAMED)
    named = server.named(session)
    assert (named.name, named.alias, named.address) == ("Ada Example", "work", "me@example.com")


def test_a_failed_read_of_the_name_leaves_the_session_without_one(make_session, caplog):
    session, _ = make_session({SEND_AS: httpx2.Response(403, json={"error": {"message": "no"}})})
    assert server.named(session).name == ""
    assert "couldn't read the sender's name" in caplog.text


def sessions_served(monkeypatch, argv):
    import uvicorn

    from gmail_mcp import cli, remote

    serving(monkeypatch, " ".join((*oauth.SCOPES, SEND)), NAMED)
    seen = []
    for module in (server, remote):
        built = module.build_server
        monkeypatch.setattr(
            module, "build_server", lambda s, *a, _b=built, **k: seen.append(s) or _b(s, *a, **k)
        )
    monkeypatch.setattr(uvicorn, "run", lambda *_a, **_k: None)
    monkeypatch.setenv("GMAIL_MCP_TOKEN_SHA256", "ab" * 32)
    monkeypatch.delenv("GMAIL_MCP_SECRETS_DIR", raising=False)
    cli.main([*argv, "--alias", "work", "--email", "me@example.com"])
    return seen


@pytest.mark.parametrize("argv", [["serve"], ["serve-http", "--public-host", "h.example"]])
def test_each_serve_command_sends_under_the_name_gmail_holds(monkeypatch, argv):
    (session,) = sessions_served(monkeypatch, argv)
    assert session.name == "Ada Example"


def unreachable(_request):
    raise httpx2.ConnectError("no route to Google")


@pytest.mark.parametrize("answer", [unreachable, ["not", "an", "object"]])
def test_any_failure_reading_the_name_leaves_the_session_without_one(make_session, answer):
    session, _ = make_session({SEND_AS: answer})
    assert server.named(session).name == ""


def sent(*senders):
    routes = {
        ("GET", "/gmail/v1/users/me/messages"): {
            "messages": [{"id": f"s{i}"} for i in range(len(senders))]
        }
    }
    for i, sender in enumerate(senders):
        routes[("GET", f"/gmail/v1/users/me/messages/s{i}")] = {
            "payload": {
                "headers": [
                    {"name": "From", "value": sender},
                    {"name": "Message-ID", "value": "<CAabc@mail.gmail.com>"},
                ]
            }
        }
    return routes


NO_NAME_IN_SETTINGS = {SEND_AS: {"sendAs": [{"sendAsEmail": "me@example.com", "displayName": ""}]}}
REFUSED = {SEND_AS: httpx2.Response(403, json={"error": {"message": "no"}})}


@pytest.mark.parametrize("settings", [NO_NAME_IN_SETTINGS, REFUSED])
def test_the_name_comes_from_sent_mail_when_the_settings_give_none(make_session, settings):
    session, _ = make_session({**settings, **sent("Ada Example <me@example.com>")})
    assert server.named(session).name == "Ada Example"


def test_the_name_in_the_settings_wins_and_sent_mail_is_not_read(make_session):
    session, fake = make_session({**NAMED, **sent("Older Name <me@example.com>")})
    assert server.named(session).name == "Ada Example"
    assert not [p for p in fake.paths() if "/messages" in p]


def test_finding_no_name_anywhere_is_logged(make_session, caplog):
    session, _ = make_session({**NO_NAME_IN_SETTINGS, **sent("me@example.com")})
    assert server.named(session).name == ""
    assert "[work] no sender's name in Gmail's settings or recent sent mail" in caplog.text


def test_sent_mail_is_not_tried_when_google_cannot_be_reached(make_session, caplog):
    session, fake = make_session({SEND_AS: unreachable, **sent("Ada Example <me@example.com>")})
    assert server.named(session).name == ""
    assert not [p for p in fake.paths() if "/messages" in p]
    assert "couldn't read the sender's name from Gmail's settings (ConnectError)" in caplog.text


def test_both_reads_refused_leaves_the_address_alone(make_session, caplog):
    refused = httpx2.Response(403, json={"error": {"message": "no"}})
    session, _ = make_session({SEND_AS: refused, ("GET", "/gmail/v1/users/me/messages"): refused})
    assert server.named(session).name == ""
    assert caplog.text.count("couldn't read the sender's name from") == 2


def test_a_search_result_says_how_to_get_the_next_page(make_session):
    session, fake = make_session(
        {("GET", f"{API_PATH}/threads"): {"threads": [], "nextPageToken": "tok-2"}}
    )
    mcp_server = server.build_server(session)

    result = call(mcp_server, "search_threads", {"query": "x", "page_token": "tok-1"})

    assert result["next_page_token"] == "tok-2"
    assert dict(fake.requests[-1].url.params)["pageToken"] == "tok-1"


def test_the_last_page_of_a_listing_names_no_next_page(make_session):
    session, _ = make_session(
        {
            ("GET", f"{API_PATH}/threads"): {"threads": []},
            ("GET", f"{API_PATH}/drafts"): {"drafts": []},
        }
    )
    mcp_server = server.build_server(session)

    assert "next_page_token" not in call(mcp_server, "search_threads", {"query": "x"})
    assert "next_page_token" not in call(mcp_server, "list_drafts", {})


def test_list_drafts_passes_its_query_and_page_token(make_session):
    session, fake = make_session(
        {("GET", f"{API_PATH}/drafts"): {"drafts": [], "nextPageToken": "d-2"}}
    )
    mcp_server = server.build_server(session)

    result = call(mcp_server, "list_drafts", {"query": "subject:x", "page_token": "d-1"})

    assert result["next_page_token"] == "d-2"
    assert result["query"] == "subject:x"
    params = dict(fake.requests[-1].url.params)
    assert (params["q"], params["pageToken"]) == ("subject:x", "d-1")


@pytest.mark.parametrize(
    ("tool", "arguments", "path"),
    [("search_threads", {"query": "x"}, "threads"), ("list_drafts", {}, "drafts")],
)
def test_an_empty_page_token_asks_for_the_first_page(make_session, tool, arguments, path):
    session, fake = make_session({("GET", f"{API_PATH}/{path}"): {}})
    mcp_server = server.build_server(session)

    call(mcp_server, tool, arguments | {"page_token": ""})

    assert "pageToken" not in dict(fake.requests[-1].url.params)
