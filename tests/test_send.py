"""The tools a mailbox gets only when it was signed in with --send."""

import base64
import email
import email.policy
import json
from email.message import EmailMessage

import anyio
import pytest
from conftest import API_PATH
from mcp.server.mcpserver.exceptions import ToolError

from gmail_mcp import gmail, server

ORIGINAL_HEADERS = [
    {"name": "Message-ID", "value": "<orig@example.org>"},
    {"name": "References", "value": "<first@example.org>"},
    {"name": "Subject", "value": "Lunch"},
    {"name": "From", "value": "Ann Other <ann@example.org>"},
    {"name": "To", "value": "me@example.com, Bob <bob@example.org>"},
    {"name": "Cc", "value": "cat@example.org, ME@example.com"},
]
ORIGINAL = {"id": "m1", "threadId": "t1", "payload": {"headers": ORIGINAL_HEADERS}}
SENT = {"id": "m9", "threadId": "t1", "labelIds": ["SENT"]}
PDF = b"%PDF-1.7\n\x00\x01\x02 not really a pdf \xff\xfe"
CSV = b"a,b\n1,2\r\n\xe9\n"


def original_raw(size: int = 0) -> dict:
    message = EmailMessage(policy=email.policy.SMTP)
    message["From"] = "Ann Other <ann@example.org>"
    message["To"] = "me@example.com"
    message["Subject"] = "Lunch"
    message["Date"] = "Thu, 10 Dec 2026 09:00:00 +0000"
    message["Message-ID"] = "<orig@example.org>"
    message.set_content("See the menu attached.\n")
    message.add_attachment(PDF, maintype="application", subtype="pdf", filename="menu.pdf")
    message.add_attachment(CSV, maintype="text", subtype="csv", filename="prices.csv")
    data = message.as_bytes() + b"x" * size
    return {
        "id": "m1",
        "threadId": "t1",
        "sizeEstimate": len(data),
        "raw": base64.urlsafe_b64encode(data).decode(),
    }


def message_route(request):
    return original_raw() if request.url.params.get("format") == "raw" else ORIGINAL


ROUTES = {
    ("GET", f"{API_PATH}/messages/m1"): message_route,
    ("POST", f"{API_PATH}/messages/send"): SENT,
    ("POST", f"{API_PATH}/drafts/send"): SENT,
}

# Each send tool: its arguments, then the one request that sends.
CALLS = {
    "send_message": (
        {"to": "a@example.org", "subject": "Hi", "body": "Hello"},
        "POST messages/send",
    ),
    "reply": ({"message_id": "m1", "body": "Yes"}, "POST messages/send"),
    "forward": ({"message_id": "m1", "to": "a@example.org"}, "POST messages/send"),
}


def call(mcp_server, name, arguments):
    result = anyio.run(mcp_server.call_tool, name, arguments)
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def tool_names(mcp_server):
    return sorted(t.name for t in anyio.run(mcp_server.list_tools))


def sent_message(fake):
    """The message in the last request, parsed, and that request's JSON body."""
    body = fake.json_body(len(fake.requests) - 1)
    raw = body["raw"]
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    return email.message_from_bytes(data, policy=email.policy.default), body


def sends(fake):
    return [p for p in fake.paths() if p.endswith("/send")]


def test_a_sending_server_adds_exactly_the_send_tools(make_session):
    session, _ = make_session({})

    assert sorted(CALLS) == sorted(server.SEND_TOOL_NAMES)
    assert tool_names(server.build_server(session, send=True)) == sorted(
        server.TOOL_NAMES + server.SEND_TOOL_NAMES
    )
    assert tool_names(server.build_server(session, manage=True, send=True)) == sorted(
        server.TOOL_NAMES + server.MANAGE_TOOL_NAMES + server.SEND_TOOL_NAMES
    )


@pytest.mark.parametrize("manage", [False, True])
def test_a_mailbox_that_did_not_opt_in_has_no_tool_that_sends(make_session, manage):
    session, _ = make_session({})
    names = tool_names(server.build_server(session, manage=manage))
    assert not set(names) & set(server.SEND_TOOL_NAMES)
    for name in names:
        assert "send" not in name
        assert "reply" not in name
        assert "forward" not in name


@pytest.mark.parametrize("tool", sorted(CALLS))
def test_each_tool_makes_its_call_and_names_the_mailbox(make_session, tool):
    arguments, expected = CALLS[tool]
    session, fake = make_session(ROUTES, alias="work", address="me@example.com")

    result = call(server.build_server(session, send=True), tool, arguments)

    assert (result["mailbox"], result["address"]) == ("work", "me@example.com")
    assert result["sent"] is True
    assert (result["message_id"], result["thread_id"]) == ("m9", "t1")
    method, path = expected.split()
    changes = [p for p in fake.paths() if not p.startswith("GET ") and p != "POST /token"]
    assert changes == [f"{method} {API_PATH}/{path}"]
    message, _ = sent_message(fake)
    assert message["From"] == "me@example.com"


@pytest.mark.parametrize("tool", sorted(CALLS))
def test_a_failure_names_the_mailbox(make_session, tool):
    session, _ = make_session({}, alias="work")
    with pytest.raises(ToolError, match=r"\[work\]"):
        anyio.run(server.build_server(session, send=True).call_tool, tool, CALLS[tool][0])


@pytest.mark.parametrize("tool", sorted(CALLS))
def test_send_tools_are_marked_as_changing_something_for_good(make_session, tool):
    session, _ = make_session({})
    tools = {t.name: t for t in anyio.run(server.build_server(session, send=True).list_tools)}
    assert tools[tool].annotations.read_only_hint is False
    assert tools[tool].annotations.destructive_hint is True
    assert tools[tool].annotations.idempotent_hint is False


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("send_message", {"draft_id": "d1/x"}),
        ("send_message", {"to": "a@example.org", "body": "x", "reply_to_message_id": "../m1"}),
        ("reply", {"message_id": "m1?x=1", "body": "x"}),
        ("forward", {"message_id": "", "to": "a@example.org"}),
    ],
)
def test_a_bad_id_is_refused_before_any_request(make_session, tool, arguments):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match="not a Gmail id"):
        anyio.run(server.build_server(session, send=True).call_tool, tool, arguments)
    assert fake.requests == []


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("send_message", {"to": "a@example.org", "subject": "Hi\r\nBcc: x@evil.test", "body": "x"}),
        ("send_message", {"to": "a@example.org\nBcc: x@evil.test", "body": "x"}),
        ("send_message", {"to": "a@example.org", "cc": "not an address", "body": "x"}),
        ("reply", {"message_id": "m1", "body": "x", "to": "a@example.org\r\nBcc: x@evil.test"}),
        ("forward", {"message_id": "m1", "to": "a@example.org", "bcc": "b@example.org\nX: y"}),
    ],
)
def test_a_header_that_would_add_another_is_refused_and_nothing_is_sent(
    make_session, tool, arguments
):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match=r"\[work\]"):
        anyio.run(server.build_server(session, send=True).call_tool, tool, arguments)
    assert sends(fake) == []


def test_sending_a_new_message_carries_its_fields(make_session):
    session, fake = make_session(ROUTES)

    result = call(
        server.build_server(session, send=True),
        "send_message",
        {
            "to": ["a@example.org", "b@example.org"],
            "cc": "c@example.org",
            "bcc": "d@example.org",
            "subject": "Hi",
            "body": "Hello there",
        },
    )

    message, body = sent_message(fake)
    assert "threadId" not in body
    assert message["To"] == "a@example.org, b@example.org"
    assert message["Cc"] == "c@example.org"
    assert message["Bcc"] == "d@example.org"
    assert message["Subject"] == "Hi"
    assert message.get_content().strip() == "Hello there"
    assert result["to"] == ["a@example.org", "b@example.org"]
    assert result["cc"] == ["c@example.org"]
    assert result["bcc"] == ["d@example.org"]
    assert result["subject"] == "Hi"


def test_an_html_body_goes_beside_the_plain_text(make_session):
    session, fake = make_session(ROUTES)

    call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "subject": "Hi", "body": "Hello", "html_body": "<b>Hello</b>"},
    )

    message, _ = sent_message(fake)
    assert message.get_content_type() == "multipart/alternative"
    assert message.get_body(("plain",)).get_content().strip() == "Hello"
    assert message.get_body(("html",)).get_content().strip() == "<b>Hello</b>"


def test_an_html_body_alone_gets_a_plain_text_version(make_session):
    session, fake = make_session(ROUTES)

    call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "subject": "Hi", "html_body": "<p>Hello <b>there</b></p>"},
    )

    message, _ = sent_message(fake)
    assert "Hello" in message.get_body(("plain",)).get_content()
    assert "<" not in message.get_body(("plain",)).get_content()


@pytest.mark.parametrize(
    "arguments",
    [
        {"subject": "Hi", "body": "x"},
        {"to": [], "body": "x"},
        {"to": "a@example.org", "subject": "Hi"},
        {"to": "a@example.org", "body": "", "html_body": ""},
    ],
)
def test_a_new_message_needs_a_recipient_and_a_body(make_session, arguments):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match=r"\[work\]"):
        anyio.run(server.build_server(session, send=True).call_tool, "send_message", arguments)
    assert sends(fake) == []


def test_sending_in_reply_to_a_message_threads_it(make_session):
    session, fake = make_session(ROUTES)

    call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "body": "x", "reply_to_message_id": "m1"},
    )

    message, body = sent_message(fake)
    assert body["threadId"] == "t1"
    assert message["Subject"] == "Re: Lunch"
    assert message["In-Reply-To"] == "<orig@example.org>"
    assert message["References"] == "<first@example.org> <orig@example.org>"


def test_sending_a_draft_sends_that_draft_and_nothing_else(make_session):
    session, fake = make_session(ROUTES)

    result = call(server.build_server(session, send=True), "send_message", {"draft_id": "d1"})

    assert sends(fake) == [f"POST {API_PATH}/drafts/send"]
    assert fake.json_body(len(fake.requests) - 1) == {"id": "d1"}
    assert result["sent"] is True
    assert result["draft_id"] == "d1"
    assert (result["message_id"], result["thread_id"]) == ("m9", "t1")


@pytest.mark.parametrize(
    "extra",
    [{"to": "a@example.org"}, {"body": "x"}, {"subject": "s"}, {"reply_to_message_id": "m1"}],
)
def test_a_draft_id_with_any_other_field_is_refused(make_session, extra):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match="draft_id alone"):
        anyio.run(
            server.build_server(session, send=True).call_tool,
            "send_message",
            {"draft_id": "d1", **extra},
        )
    assert sends(fake) == []


def test_a_reply_goes_to_the_sender_in_the_same_thread(make_session):
    session, fake = make_session(ROUTES)

    result = call(
        server.build_server(session, send=True), "reply", {"message_id": "m1", "body": "Yes"}
    )

    message, body = sent_message(fake)
    assert body["threadId"] == "t1"
    assert message["To"] == "ann@example.org"
    assert message["Cc"] is None
    assert message["Subject"] == "Re: Lunch"
    assert message["In-Reply-To"] == "<orig@example.org>"
    assert message["References"] == "<first@example.org> <orig@example.org>"
    assert result["to"] == ["ann@example.org"]
    assert result["cc"] == []


def test_a_reply_to_all_adds_the_other_recipients_but_not_this_mailbox(make_session):
    session, fake = make_session(ROUTES, address="me@example.com")

    result = call(
        server.build_server(session, send=True),
        "reply",
        {"message_id": "m1", "body": "Yes", "reply_all": True},
    )

    message, _ = sent_message(fake)
    assert message["To"] == "ann@example.org"
    assert message["Cc"] == "bob@example.org, cat@example.org"
    assert result["cc"] == ["bob@example.org", "cat@example.org"]


def with_headers(**changes):
    headers = [h for h in ORIGINAL_HEADERS if h["name"] not in changes]
    headers += [{"name": name.replace("_", "-"), "value": value} for name, value in changes.items()]
    return {("GET", f"{API_PATH}/messages/m1"): {**ORIGINAL, "payload": {"headers": headers}}}


def test_a_reply_honours_reply_to(make_session):
    session, fake = make_session({**ROUTES, **with_headers(Reply_To="list@example.org")})

    call(server.build_server(session, send=True), "reply", {"message_id": "m1", "body": "Yes"})

    message, _ = sent_message(fake)
    assert message["To"] == "list@example.org"


def test_a_reply_to_ones_own_message_goes_to_its_recipients(make_session):
    routes = {**ROUTES, **with_headers(From="Me <ME@example.com>", To="bob@example.org")}
    session, fake = make_session(routes, address="me@example.com")

    call(
        server.build_server(session, send=True),
        "reply",
        {"message_id": "m1", "body": "And another thing", "reply_all": True},
    )

    message, _ = sent_message(fake)
    assert message["To"] == "bob@example.org"
    assert message["Cc"] == "cat@example.org"


def test_a_reply_can_name_its_own_recipients(make_session):
    session, fake = make_session(ROUTES)

    call(
        server.build_server(session, send=True),
        "reply",
        {
            "message_id": "m1",
            "body": "Yes",
            "reply_all": True,
            "to": "x@example.org",
            "cc": ["y@example.org"],
            "bcc": "z@example.org",
        },
    )

    message, _ = sent_message(fake)
    assert message["To"] == "x@example.org"
    assert message["Cc"] == "y@example.org"
    assert message["Bcc"] == "z@example.org"


def test_a_reply_with_nobody_to_send_to_is_refused(make_session):
    session, fake = make_session({**ROUTES, **with_headers(From="")})
    with pytest.raises(ToolError, match="nobody to reply to"):
        anyio.run(
            server.build_server(session, send=True).call_tool,
            "reply",
            {"message_id": "m1", "body": "Yes"},
        )
    assert sends(fake) == []


def test_a_forward_carries_the_text_and_every_attachment_byte_for_byte(make_session):
    session, fake = make_session(ROUTES)

    result = call(
        server.build_server(session, send=True),
        "forward",
        {"message_id": "m1", "to": "a@example.org", "body": "FYI"},
    )

    message, body = sent_message(fake)
    assert body["threadId"] == "t1"
    assert message["To"] == "a@example.org"
    assert message["Subject"] == "Fwd: Lunch"
    text = message.get_body(("plain",)).get_content()
    assert text.startswith("FYI")
    assert "Forwarded message" in text
    assert "From: Ann Other <ann@example.org>" in text
    assert "Subject: Lunch" in text
    assert "See the menu attached." in text
    attachments = {a.get_filename(): a for a in message.iter_attachments()}
    assert sorted(attachments) == ["menu.pdf", "prices.csv"]
    assert attachments["menu.pdf"].get_content_type() == "application/pdf"
    assert attachments["menu.pdf"].get_payload(decode=True) == PDF
    assert attachments["prices.csv"].get_content_type() == "text/csv"
    assert attachments["prices.csv"].get_payload(decode=True) == CSV
    assert result["subject"] == "Fwd: Lunch"
    assert result["attachments"] == ["menu.pdf", "prices.csv"]


def test_a_forward_does_not_stack_prefixes(make_session):
    raw = original_raw()
    data = base64.urlsafe_b64decode(raw["raw"]).replace(b"Subject: Lunch", b"Subject: FWD: Lunch")
    routes = {
        **ROUTES,
        ("GET", f"{API_PATH}/messages/m1"): {
            **raw,
            "raw": base64.urlsafe_b64encode(data).decode(),
        },
    }
    session, fake = make_session(routes)

    call(server.build_server(session, send=True), "forward", {"message_id": "m1", "to": "a@b.org"})

    message, _ = sent_message(fake)
    assert message["Subject"] == "FWD: Lunch"


def test_a_forward_needs_a_recipient(make_session):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match=r"\[work\]"):
        anyio.run(
            server.build_server(session, send=True).call_tool,
            "forward",
            {"message_id": "m1", "to": []},
        )
    assert sends(fake) == []


def test_a_forward_of_too_large_a_message_is_refused_before_it_is_fetched(make_session):
    too_big = {**ORIGINAL, "sizeEstimate": gmail.MAX_FORWARD_BYTES + 1}
    fetched = []

    def route(request):
        fetched.append(request.url.params.get("format"))
        return too_big

    session, fake = make_session({**ROUTES, ("GET", f"{API_PATH}/messages/m1"): route})
    with pytest.raises(ToolError, match="too large to forward"):
        anyio.run(
            server.build_server(session, send=True).call_tool,
            "forward",
            {"message_id": "m1", "to": "a@example.org"},
        )
    assert "raw" not in fetched
    assert sends(fake) == []


def test_a_forward_larger_than_its_estimate_is_still_refused(make_session):
    def route(request):
        if request.url.params.get("format") == "raw":
            return original_raw(size=gmail.MAX_FORWARD_BYTES)
        return ORIGINAL

    session, fake = make_session({**ROUTES, ("GET", f"{API_PATH}/messages/m1"): route})
    with pytest.raises(ToolError, match="too large to forward"):
        anyio.run(
            server.build_server(session, send=True).call_tool,
            "forward",
            {"message_id": "m1", "to": "a@example.org"},
        )
    assert sends(fake) == []


def test_no_tool_of_a_mailbox_that_did_not_opt_in_reaches_a_send_endpoint(make_session):
    """Every tool such a mailbox has, called once: none of the requests sends."""
    import test_manage

    routes = {
        **test_manage.ROUTES,
        ("GET", f"{API_PATH}/messages/m1"): ORIGINAL,
        ("POST", f"{API_PATH}/drafts"): test_manage.DRAFT,
    }
    session, fake = make_session(routes)
    mcp_server = server.build_server(session, manage=True)
    for tool, (arguments, _) in test_manage.CALLS.items():
        call(mcp_server, tool, arguments)
    call(mcp_server, "create_draft", {"to": "a@example.org", "body": "x"})

    assert sends(fake) == []
