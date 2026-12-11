"""The tools a mailbox gets only when it was signed in with --send."""

import base64
import email
import email.policy
import json
from email.message import EmailMessage

import anyio
import pytest
from conftest import API_PATH, FAILED_FROM_READS
from mcp.server.mcpserver.exceptions import ToolError

from gmail_mcp import gmail, mime, server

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
    ("GET", f"{API_PATH}/drafts/d1"): {
        "id": "d1",
        "message": {
            "id": "m8",
            "payload": {
                "headers": [
                    {"name": "From", "value": "Me <me@example.com>"},
                    {"name": "To", "value": "Ann <ann@example.org>, bob@example.org"},
                    {"name": "Bcc", "value": "hidden@example.org"},
                    {"name": "Subject", "value": "Ready to go"},
                ]
            },
        },
    },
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
    assert message["From"] is None, "Gmail writes From itself"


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
    assert message.get_body(("plain",)).get_content().strip() == "Hello there"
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
    assert result["to"] == ["ann@example.org", "bob@example.org"]
    assert result["cc"] == []
    assert result["bcc"] == ["hidden@example.org"]
    assert result["subject"] == "Ready to go"


@pytest.mark.parametrize(
    "sender", ["Someone Else <other@example.com>", "me@example.com, other@example.com", "nonsense"]
)
def test_a_draft_from_another_address_is_not_sent(make_session, sender):
    draft = {"id": "d1", "message": {"payload": {"headers": [{"name": "From", "value": sender}]}}}
    session, fake = make_session({**ROUTES, ("GET", f"{API_PATH}/drafts/d1"): draft})
    with pytest.raises(ToolError, match="From isn't one of this mailbox's addresses"):
        anyio.run(
            server.build_server(session, send=True).call_tool, "send_message", {"draft_id": "d1"}
        )
    assert sends(fake) == []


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


def test_a_reply_that_would_not_go_to_the_sender_is_refused_and_says_where(make_session):
    """The approval prompt shows no recipients, so a Reply-To can't redirect a reply unseen."""
    session, fake = make_session({**ROUTES, **with_headers(Reply_To="list@example.org")})

    with pytest.raises(ToolError, match=r"list@example\.org.*give `to`"):
        anyio.run(
            server.build_server(session, send=True).call_tool,
            "reply",
            {"message_id": "m1", "body": "Yes"},
        )
    assert sends(fake) == []

    call(
        server.build_server(session, send=True),
        "reply",
        {"message_id": "m1", "body": "Yes", "to": "list@example.org"},
    )
    message, _ = sent_message(fake)
    assert message["To"] == "list@example.org"


def test_a_reply_to_ones_own_message_needs_its_recipients_named(make_session):
    routes = {**ROUTES, **with_headers(From="Me <ME@example.com>", To="bob@example.org")}
    session, fake = make_session(routes, address="me@example.com")
    arguments = {"message_id": "m1", "body": "And another thing", "reply_all": True}

    with pytest.raises(ToolError, match=r"bob@example\.org.*give `to`"):
        anyio.run(server.build_server(session, send=True).call_tool, "reply", arguments)
    assert sends(fake) == []

    call(server.build_server(session, send=True), "reply", {**arguments, "to": "bob@example.org"})
    message, _ = sent_message(fake)
    assert message["To"] == "bob@example.org"
    assert message["Cc"] == "cat@example.org"


def test_a_reply_to_all_never_copies_someone_it_already_goes_to(make_session):
    session, fake = make_session(ROUTES)

    call(
        server.build_server(session, send=True),
        "reply",
        {"message_id": "m1", "body": "Yes", "reply_all": True, "to": "BOB@example.org"},
    )

    message, _ = sent_message(fake)
    assert message["To"] == "BOB@example.org"
    assert message["Cc"] == "cat@example.org"


def test_reading_a_message_shows_its_reply_to(make_session):
    session, _ = make_session(with_headers(Reply_To="list@example.org"))
    result = call(server.build_server(session), "get_message", {"message_id": "m1"})
    assert result["reply_to"] == "list@example.org"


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


def raw_of(message) -> dict:
    data = message if isinstance(message, bytes) else message.as_bytes()
    return {"id": "m1", "threadId": "t1", "raw": base64.urlsafe_b64encode(data).decode()}


def forwarding(make_session, raw: dict, full: dict | None = None):
    def route(request):
        if request.url.params.get("format") == "raw":
            return raw
        return {**ORIGINAL, "payload": {**ORIGINAL["payload"], **(full or {})}}

    return make_session({**ROUTES, ("GET", f"{API_PATH}/messages/m1"): route})


APPLE_MAIL = b"""From: Ann <ann@example.org>
To: me@example.com
Subject: Contract
Date: Thu, 10 Dec 2026 09:00:00 +0000
MIME-Version: 1.0
Content-Type: multipart/alternative; boundary="alt"

--alt
Content-Type: text/plain; charset=utf-8

Please sign.
--alt
Content-Type: multipart/mixed; boundary="mix"

--mix
Content-Type: text/html; charset=utf-8

<p>Please sign.</p>
--mix
Content-Type: application/pdf; name="doc.pdf"
Content-Disposition: attachment; filename="doc.pdf"
Content-Transfer-Encoding: base64

JVBERi0xLjc=
--mix--
--alt--
""".replace(b"\n", b"\r\n")

NESTED = b"""From: Ann <ann@example.org>
To: me@example.com
Subject: Two files
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="outer"

--outer
Content-Type: text/plain

Both attached.
--outer
Content-Type: multipart/mixed; boundary="inner"

--inner
Content-Type: application/pdf
Content-Disposition: attachment; filename="one.pdf"
Content-Transfer-Encoding: base64

b25l
--inner
Content-Type: text/csv; charset=iso-8859-1
Content-Disposition: attachment; filename="two.csv"
Content-Transfer-Encoding: base64

Y2Fm6Q==
--inner--
--outer--
""".replace(b"\n", b"\r\n")


def test_a_forward_carries_a_file_from_a_message_laid_out_as_apple_mail_does(make_session):
    session, fake = forwarding(make_session, raw_of(APPLE_MAIL))

    result = call(
        server.build_server(session, send=True),
        "forward",
        {"message_id": "m1", "to": "a@example.org"},
    )

    message, _ = sent_message(fake)
    files = {a.get_filename(): a.get_payload(decode=True) for a in message.iter_attachments()}
    assert files == {"doc.pdf": b"%PDF-1.7"}
    assert result["attachments"] == ["doc.pdf"]
    assert "Please sign." in message.get_body(("plain",)).get_content()


def test_a_forward_carries_every_file_of_a_nested_message_with_its_charset(make_session):
    session, fake = forwarding(make_session, raw_of(NESTED))

    result = call(
        server.build_server(session, send=True),
        "forward",
        {"message_id": "m1", "to": "a@example.org"},
    )

    message, _ = sent_message(fake)
    files = {a.get_filename(): a for a in message.iter_attachments()}
    assert result["attachments"] == ["one.pdf", "two.csv"]
    assert files["one.pdf"].get_payload(decode=True) == b"one"
    assert files["two.csv"].get_payload(decode=True) == b"caf\xe9"
    assert files["two.csv"].get_content_type() == "text/csv"
    assert files["two.csv"].get_content_charset() == "iso-8859-1"
    assert files["two.csv"].get_content() == "café"


def test_a_forward_carries_an_attached_message_as_one_file(make_session):
    inner = EmailMessage(policy=email.policy.SMTP)
    inner["Subject"] = "Inner"
    inner.set_content("inner text")
    inner.add_attachment(b"x", maintype="application", subtype="pdf", filename="inner.pdf")
    outer = EmailMessage(policy=email.policy.SMTP)
    outer["From"] = "ann@example.org"
    outer["Subject"] = "See attached mail"
    outer.set_content("outer text")
    outer.add_attachment(inner, filename="inner.eml")
    as_gmail_lists_it = {
        "parts": [
            {"partId": "0", "filename": "", "mimeType": "text/plain"},
            {
                "partId": "1",
                "filename": "inner.eml",
                "mimeType": "message/rfc822",
                "parts": [
                    {"partId": "1.1", "filename": "inner.pdf", "mimeType": "application/pdf"}
                ],
            },
        ]
    }
    session, fake = forwarding(make_session, raw_of(outer), as_gmail_lists_it)

    result = call(
        server.build_server(session, send=True),
        "forward",
        {"message_id": "m1", "to": "a@example.org"},
    )

    message, _ = sent_message(fake)
    (file,) = message.iter_attachments()
    assert result["attachments"] == ["inner.eml"]
    assert b"inner text" in file.get_payload(decode=True)
    assert b"inner.pdf" in file.get_payload(decode=True)


def test_a_forward_that_would_leave_a_file_behind_is_refused(make_session):
    """Gmail lists a file this server didn't find in the message: nothing is sent."""
    listed = {"parts": [{"partId": "1", "filename": "lost.pdf", "mimeType": "application/pdf"}]}
    session, fake = forwarding(make_session, raw_of(APPLE_MAIL), listed)

    with pytest.raises(ToolError, match=r"lost\.pdf.*forward it from Gmail"):
        anyio.run(
            server.build_server(session, send=True).call_tool,
            "forward",
            {"message_id": "m1", "to": "a@example.org"},
        )
    assert sends(fake) == []


def test_the_html_of_a_forward_shows_the_original_as_text_not_markup(make_session):
    hostile = EmailMessage(policy=email.policy.SMTP)
    hostile["From"] = "ann@example.org"
    hostile["Subject"] = "</pre><script>alert(1)</script>"
    hostile.set_content("</pre><img src=x onerror=alert(2)> & more")
    session, fake = forwarding(make_session, raw_of(hostile))

    call(
        server.build_server(session, send=True),
        "forward",
        {"message_id": "m1", "to": "a@example.org", "html_body": "<b>FYI</b>"},
    )

    message, _ = sent_message(fake)
    markup = message.get_body(("html",)).get_content()
    assert markup.startswith("<b>FYI</b>")
    assert "<script>" not in markup
    assert "<img" not in markup
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in markup
    assert "&amp; more" in markup
    plain = message.get_body(("plain",)).get_content()
    assert plain.startswith("FYI")


def test_a_forward_refuses_an_attachment_name_that_would_add_a_header(make_session):
    raw = APPLE_MAIL.replace(
        b'Content-Disposition: attachment; filename="doc.pdf"',
        b"Content-Disposition: attachment; filename*=utf-8''a%0D%0AX-Evil%3A%20y.pdf",
    )
    session, fake = forwarding(make_session, raw_of(raw))

    with pytest.raises(ToolError, match=r"\[work\]"):
        anyio.run(
            server.build_server(session, send=True).call_tool,
            "forward",
            {"message_id": "m1", "to": "a@example.org"},
        )
    assert sends(fake) == []


def test_a_forward_is_not_marked_as_a_reply(make_session):
    session, fake = make_session(ROUTES)

    call(server.build_server(session, send=True), "forward", {"message_id": "m1", "to": "a@b.org"})

    message, body = sent_message(fake)
    assert body["threadId"] == "t1"
    assert message["In-Reply-To"] is None
    assert message["References"] is None


def test_a_forward_of_text_in_an_unknown_charset_still_goes(make_session):
    raw = APPLE_MAIL.replace(b"text/plain; charset=utf-8", b"text/plain; charset=x-unknown-zz")
    session, fake = forwarding(make_session, raw_of(raw))

    call(server.build_server(session, send=True), "forward", {"message_id": "m1", "to": "a@b.org"})

    message, _ = sent_message(fake)
    assert "Please sign." in message.get_body(("plain",)).get_content()


@pytest.mark.parametrize("header", ["Subject", "Message-ID", "References"])
def test_a_reply_to_a_message_with_a_broken_header_adds_no_header(make_session, header):
    routes = {
        **ROUTES,
        **with_headers(**{header.replace("-", "_"): "x\r\n y\x00\nBcc: e@evil.test"}),
    }
    session, fake = make_session(routes)

    try:
        call(server.build_server(session, send=True), "reply", {"message_id": "m1", "body": "Yes"})
    except ToolError as error:
        assert "[work]" in str(error)
        assert sends(fake) == []
    else:
        message, _ = sent_message(fake)
        assert message["Bcc"] is None


NAMELESS = b"""From: Ann <ann@example.org>
To: me@example.com
Subject: Invite
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="mix"

--mix
Content-Type: text/plain

See you there.
--mix
Content-Type: application/pdf
Content-Transfer-Encoding: base64

JVBERi0xLjc=
--mix
Content-Type: text/calendar; method=REQUEST; charset=utf-8

BEGIN:VCALENDAR
END:VCALENDAR
--mix
Content-Type: message/rfc822

Subject: An attached message with no name

inner text
--mix
Content-Type: multipart/related; boundary="rel"

--rel
Content-Type: text/html

<p>See you there. <img src="cid:logo"></p>
--rel
Content-Type: image/png
Content-ID: <logo>
Content-Transfer-Encoding: base64

iVBORw==
--rel--
--mix--
""".replace(b"\n", b"\r\n")


def test_a_forward_carries_files_that_have_no_name(make_session):
    session, fake = forwarding(make_session, raw_of(NAMELESS))

    result = call(
        server.build_server(session, send=True),
        "forward",
        {"message_id": "m1", "to": "a@example.org"},
    )

    message, _ = sent_message(fake)
    files = [(a.get_content_type(), a.get_payload(decode=True)) for a in message.iter_attachments()]
    assert files[0] == ("application/pdf", b"%PDF-1.7")
    assert files[1][0] == "text/calendar"
    assert b"BEGIN:VCALENDAR" in files[1][1]
    assert b"inner text" in files[2][1]
    assert len(files) == 3, "the picture shown inside the HTML body isn't a file"
    assert result["attachments"] == ["attachment-1", "attachment-2", "attached-3.eml"]
    assert "See you there." in message.get_body(("plain",)).get_content()


def test_a_forward_is_refused_when_one_of_two_files_with_one_name_is_missing(make_session):
    twice = {
        "parts": [
            {"partId": "1", "filename": "doc.pdf", "mimeType": "application/pdf"},
            {"partId": "2", "filename": "doc.pdf", "mimeType": "application/pdf"},
        ]
    }
    session, fake = forwarding(make_session, raw_of(APPLE_MAIL), twice)

    with pytest.raises(ToolError, match=r"doc\.pdf.*forward it from Gmail"):
        anyio.run(
            server.build_server(session, send=True).call_tool,
            "forward",
            {"message_id": "m1", "to": "a@example.org"},
        )
    assert sends(fake) == []


def test_sending_a_draft_asks_gmail_only_for_what_drafts_get_takes(make_session):
    session, fake = make_session(ROUTES)
    call(server.build_server(session, send=True), "send_message", {"draft_id": "d1"})
    (read,) = [r for r in fake.requests if r.method == "GET"]
    assert dict(read.url.params) == {"format": "metadata"}


@pytest.mark.parametrize("tool", sorted(CALLS))
def test_mail_goes_out_with_no_from_and_answers_with_the_one_gmail_wrote(make_session, tool):
    arguments, _ = CALLS[tool]
    session, fake = make_session(ROUTES)
    fake.written_from = "Ada Example <me@example.com>"

    result = call(server.build_server(session, send=True), tool, arguments)

    message, _ = sent_message(fake)
    assert message["From"] is None
    assert result["from"] == "Ada Example <me@example.com>"
    assert "from_unconfirmed" not in result
    (read,) = fake.read_back
    assert read.url.path == f"{API_PATH}/messages/{result['message_id']}"


@pytest.mark.parametrize("failure", FAILED_FROM_READS)
@pytest.mark.parametrize("tool", sorted(CALLS))
def test_mail_that_went_out_is_reported_sent_even_if_its_sender_cannot_be_read(
    make_session, caplog, tool, failure
):
    arguments, _ = CALLS[tool]
    session, fake = make_session(ROUTES)
    fake.written_from = failure

    result = call(server.build_server(session, send=True), tool, arguments)

    assert (result["sent"], result["from"]) == (True, "me@example.com")
    assert result["from_unconfirmed"] is True  # the address meant, not one Gmail was seen to use
    assert fake.paths().count(f"POST {API_PATH}/messages/send") == 1
    assert "[work] couldn't read the sender Gmail wrote" in caplog.text


def test_the_sender_is_read_once_and_briefly_so_a_sent_message_is_answered_soon(make_session):
    arguments, _ = CALLS["send_message"]
    session, fake = make_session(ROUTES)
    fake.written_from = None  # a server error, which any other GET would try again

    call(server.build_server(session, send=True), "send_message", arguments)

    (read,) = fake.read_back
    assert fake.waits == []
    assert set(read.extensions["timeout"].values()) == {gmail.FROM_READ_SECONDS}


PNG = b"\x89PNG\r\n\x1a\n\x00\x01 not really a png \xff"
FORMATTED = '<p>See the <b>menu</b> at <a href="https://example.org/m">this link</a>.</p>'


def formatted(markup: str = FORMATTED, *pictures: dict, plain: str = "See the menu.") -> dict:
    """A message with a plain and an HTML version, and pictures the HTML may show."""
    message = EmailMessage(policy=email.policy.SMTP)
    message["From"] = "Ann Other <ann@example.org>"
    message["To"] = "me@example.com"
    message["Subject"] = "Lunch"
    message["Date"] = "Thu, 10 Dec 2026 09:00:00 +0000"
    message.set_content(plain)
    message.add_alternative(markup, subtype="html")
    for picture in pictures:
        message.get_payload()[-1].add_related(PNG, maintype="image", subtype="png", **picture)
    return raw_of(message)


def forward_of(make_session, raw: dict, **arguments):
    session, fake = forwarding(make_session, raw)
    result = call(
        server.build_server(session, send=True),
        "forward",
        {"message_id": "m1", "to": "a@example.org"} | arguments,
    )
    return sent_message(fake)[0], result


def shown_inside(message) -> dict:
    """The pictures the HTML version carries beside it, by Content-ID."""
    related = next(p for p in message.walk() if p.get_content_type() == "multipart/related")
    return {
        p["Content-ID"]: p.get_payload(decode=True)
        for p in related.iter_parts()
        if p.get_content_maintype() == "image"
    }


def test_a_forward_keeps_the_formatting_of_the_original(make_session):
    message, _ = forward_of(make_session, formatted(), body="FYI")

    markup = message.get_body(("html",)).get_content()
    assert FORMATTED in markup
    assert markup.index("FYI") < markup.index("Forwarded message") < markup.index(FORMATTED)
    assert "From: Ann Other &lt;ann@example.org&gt;" in markup
    plain = message.get_body(("plain",)).get_content()
    assert plain.startswith("FYI") and "See the menu." in plain and "<b>" not in plain


def test_a_plain_note_on_a_formatted_forward_is_shown_as_text(make_session):
    message, _ = forward_of(make_session, formatted(), body="a <b>bold</b> claim\nline two")

    markup = message.get_body(("html",)).get_content()
    assert markup.startswith("a &lt;b&gt;bold&lt;/b&gt; claim<br>line two")


def test_a_forward_of_a_plain_message_with_a_plain_note_has_an_html_version_too(make_session):
    message, _ = forward_of(make_session, original_raw(), body="FYI")

    markup = message.get_body(("html",)).get_content()
    assert markup.startswith('FYI<br><pre style="white-space: pre-wrap">')
    assert "Subject: Lunch" in markup


def test_headers_stay_text_in_a_forward_that_keeps_the_original_markup(make_session):
    raw = formatted()
    hostile = email.message_from_bytes(
        base64.urlsafe_b64decode(raw["raw"]), policy=email.policy.SMTP
    )
    hostile.replace_header("Subject", "<script>alert(1)</script>")

    message, _ = forward_of(make_session, raw_of(hostile))

    markup = message.get_body(("html",)).get_content()
    assert "<script>" not in markup
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in markup
    assert FORMATTED in markup


def test_a_forward_carries_a_picture_the_original_shows_inside_its_text(make_session):
    raw = formatted('<p>Logo: <img src="cid:logo@example.org"></p>', {"cid": "<logo@example.org>"})

    message, result = forward_of(make_session, raw)

    assert shown_inside(message) == {"<logo@example.org>": PNG}
    assert 'src="cid:logo@example.org"' in message.get_body(("html",)).get_content()
    assert list(message.iter_attachments()) == []
    assert result["attachments"] == []


def test_a_named_picture_shown_inside_the_text_is_carried_once(make_session):
    raw = formatted(
        '<img src="cid:logo@example.org">', {"cid": "<logo@example.org>", "filename": "logo.png"}
    )
    session, fake = forwarding(make_session, raw, {"parts": [{"filename": "logo.png"}]})

    call(server.build_server(session, send=True), "forward", {"message_id": "m1", "to": "a@b.org"})

    message, _ = sent_message(fake)
    assert shown_inside(message) == {"<logo@example.org>": PNG}
    assert list(message.iter_attachments()) == []
    pictures = [p for p in message.walk() if p.get_content_maintype() == "image"]
    assert [p.get_filename() for p in pictures] == ["logo.png"]


def test_a_named_picture_the_text_does_not_show_stays_an_attachment(make_session):
    raw = formatted(FORMATTED, {"cid": "<unused@example.org>", "filename": "photo.png"})

    message, result = forward_of(make_session, raw)

    assert [a.get_filename() for a in message.iter_attachments()] == ["photo.png"]
    assert not [p for p in message.walk() if p.get_content_type() == "multipart/related"]
    assert result["attachments"] == ["photo.png"]


@pytest.mark.parametrize("content_id", ["<a b@example.org>", "<a<b>@example.org>", "<>"])
def test_a_content_id_that_cannot_be_written_back_is_not_shown_inside(make_session, content_id):
    raw = formatted(f'<img src="cid:{content_id[1:-1]}">', {"filename": "odd.png"})
    odd = email.message_from_bytes(base64.urlsafe_b64decode(raw["raw"]), policy=email.policy.SMTP)
    picture = next(p for p in odd.walk() if p.get_content_maintype() == "image")
    del picture["Content-ID"]
    picture["Content-ID"] = content_id

    message, _ = forward_of(make_session, raw_of(odd))

    assert not [p for p in message.walk() if p.get_content_type() == "multipart/related"]
    assert [a.get_filename() for a in message.iter_attachments()] == ["odd.png"]


def test_a_picture_whose_content_id_only_starts_another_stays_an_attachment(make_session):
    raw = formatted(
        '<img src="cid:logo2@example.org">',
        {"cid": "<logo2@example.org>"},
        {"cid": "<logo>", "filename": "logo.png"},
    )

    message, _ = forward_of(make_session, raw)

    assert list(shown_inside(message)) == ["<logo2@example.org>"]
    assert [a.get_filename() for a in message.iter_attachments()] == ["logo.png"]


@pytest.mark.parametrize(
    "markup",
    [
        "<p>hello</p><!-- cid:pic1 -->",
        "<p>the acid:pic1 test</p>",
        "<p>cid:pic1</p>",
        '<a title="cid:pic1">x</a>',
    ],
)
def test_a_file_is_not_hidden_by_text_that_only_mentions_its_content_id(make_session, markup):
    raw = formatted(markup, {"cid": "<pic1>", "filename": "invoice.png"})

    message, result = forward_of(make_session, raw)

    assert [a.get_filename() for a in message.iter_attachments()] == ["invoice.png"]
    assert result["attachments"] == ["invoice.png"]
    assert result["inline_pictures"] == []


@pytest.mark.parametrize(
    "markup",
    [
        '<img src="CID:pic1">',
        "<img SRC = 'cid:pic1'>",
        "<img src=cid:pic1>",
        '<td background="cid:pic1">x</td>',
        '<div style="background: url(cid:pic1)">x</div>',
        "<div style=\"background: url( 'cid:pic1' )\">x</div>",
    ],
)
def test_a_picture_is_found_however_the_html_points_at_it(make_session, markup):
    message, result = forward_of(make_session, formatted(markup, {"cid": "<pic1>"}))

    assert shown_inside(message) == {"<pic1>": PNG}
    assert result["inline_pictures"] == ["(no name)"]


def test_the_result_of_a_forward_names_the_pictures_inside_its_text(make_session):
    raw = formatted('<img src="cid:pic1">', {"cid": "<pic1>", "filename": "logo.png"})

    message, result = forward_of(make_session, raw)

    assert result["inline_pictures"] == ["logo.png"]
    assert result["attachments"] == []
    picture = next(p for p in message.walk() if p.get_content_maintype() == "image")
    assert picture.get_content_disposition() == "inline"


def test_pictures_and_files_travel_together_in_one_forward(make_session):
    raw = formatted('<img src="cid:pic1">', {"cid": "<pic1>"})
    both = email.message_from_bytes(base64.urlsafe_b64decode(raw["raw"]), policy=email.policy.SMTP)
    both.add_attachment(PDF, maintype="application", subtype="pdf", filename="menu.pdf")

    message, result = forward_of(make_session, raw_of(both))

    assert message.get_content_type() == "multipart/mixed"
    body, file = message.iter_parts()
    assert body.get_content_type() == "multipart/alternative"
    plain, formatted_part = body.iter_parts()
    assert plain.get_content_type() == "text/plain"
    assert formatted_part.get_content_type() == "multipart/related"
    assert shown_inside(message) == {"<pic1>": PNG}
    assert file.get_filename() == "menu.pdf" and file.get_payload(decode=True) == PDF
    assert result["attachments"] == ["menu.pdf"]


def test_a_forward_is_refused_when_a_listed_picture_could_not_be_read_out(make_session):
    raw = formatted('<img src="cid:pic1">', {"cid": "<pic1>", "filename": "logo.png"})
    listed = {"parts": [{"filename": "logo.png"}, {"filename": "other.png"}]}
    session, fake = forwarding(make_session, raw, listed)

    with pytest.raises(ToolError, match=r"other\.png.*forward it from Gmail"):
        call(
            server.build_server(session, send=True),
            "forward",
            {"message_id": "m1", "to": "a@example.org"},
        )

    assert sends(fake) == []


@pytest.mark.parametrize("content_id", ["a>\r\nX: 1", "a b", "", "<a>"])
def test_a_message_is_not_built_around_a_content_id_a_header_cannot_carry(content_id):
    from gmail_mcp import mime

    picture = mime.Inline(content_id, mime.Attachment("", "image/png", PNG))

    with pytest.raises(mime.DraftError, match="Content-ID"):
        mime.build_raw_message(["a@example.org"], "s", "b", html_body="<p>b</p>", inline=[picture])


@pytest.mark.parametrize("opening", ["<img src=", "<img src = '", '<div style="x: url(', "url('"])
def test_a_long_run_of_spaces_in_the_html_does_not_stall_a_forward(opening):
    import time

    from gmail_mcp import mime

    picture = EmailMessage()
    picture.set_content(PNG, maintype="image", subtype="png", cid="<pic1>")
    markup = opening + " " * 50_000 + "x"

    started = time.perf_counter()
    assert mime._shown_by(picture, markup) == ""
    assert time.perf_counter() - started < 1.0


@pytest.mark.parametrize(
    "markup",
    [
        '<div style="background:url(&quot;cid:pic1&quot;)">x</div>',
        "<div style='background:url(&#39;cid:pic1&#39;)'>x</div>",
    ],
)
def test_a_picture_is_found_through_quotes_written_as_entities(make_session, markup):
    message, _ = forward_of(make_session, formatted(markup, {"cid": "<pic1>"}))

    assert shown_inside(message) == {"<pic1>": PNG}


def test_an_ampersand_does_not_end_a_content_id(make_session):
    raw = formatted(
        '<img src="cid:a&b"> <img src=cid:c&x=2>',
        {"cid": "<a&b>"},
        {"cid": "<a>", "filename": "a.png"},
        {"cid": "<c>", "filename": "c.png"},
    )

    message, _ = forward_of(make_session, raw)

    assert list(shown_inside(message)) == ["<a&b>"]
    assert sorted(a.get_filename() for a in message.iter_attachments()) == ["a.png", "c.png"]


def test_a_quote_written_as_an_entity_in_capitals_ends_a_content_id(make_session):
    markup = '<div style="background:url(&QUOT;cid:pic1&QUOT;)">x</div>'

    message, _ = forward_of(make_session, formatted(markup, {"cid": "<pic1>"}))

    assert shown_inside(message) == {"<pic1>": PNG}


ATTRIBUTION = "On Thu, 10 Dec 2026 09:00:00 +0000, Ann Other <ann@example.org> wrote:"


def plain_original(text: str) -> dict:
    message = EmailMessage(policy=email.policy.SMTP)
    message["From"] = "Ann Other <ann@example.org>"
    message["To"] = "me@example.com"
    message["Subject"] = "Lunch"
    message["Date"] = "Thu, 10 Dec 2026 09:00:00 +0000"
    message.set_content(text)
    return raw_of(message)


def reply_to(make_session, raw: dict, tool: str = "reply", **arguments):
    session, fake = forwarding(make_session, raw)
    result = call(
        server.build_server(session, send=True),
        tool,
        {"message_id": "m1", "body": "Yes"} | arguments,
    )
    return sent_message(fake)[0], result


def test_a_reply_quotes_the_original_after_its_own_text(make_session):
    message, result = reply_to(make_session, original_raw())

    assert (
        message.get_body(("plain",)).get_content().replace("\r\n", "\n")
        == f"Yes\n\n{ATTRIBUTION}\n> See the menu attached.\n"
    )
    assert list(message.iter_attachments()) == []
    assert result["quoted_original"] is True


def test_a_reply_to_a_formatted_message_quotes_its_formatting(make_session):
    message, _ = reply_to(make_session, formatted(), body="a <b>bold</b> yes")

    markup = message.get_body(("html",)).get_content().replace("\r\n", "\n")
    assert markup.startswith("a &lt;b&gt;bold&lt;/b&gt; yes<br>")
    assert f"<blockquote{mime.QUOTE_STYLE}>{FORMATTED}" in markup
    assert "Ann Other &lt;ann@example.org&gt; wrote:" in markup
    plain = message.get_body(("plain",)).get_content().replace("\r\n", "\n")
    assert plain.endswith(f"{ATTRIBUTION}\n> See the menu.\n")


def test_a_reply_to_a_plain_message_with_a_plain_body_quotes_it_as_html_too(make_session):
    message, _ = reply_to(make_session, original_raw())

    markup = message.get_body(("html",)).get_content()
    assert markup.startswith("Yes<br><div>")
    assert f'<blockquote{mime.QUOTE_STYLE}><pre style="white-space: pre-wrap">' in markup
    assert "<br>&gt; " not in markup, "the original is set off as a quotation, not with > marks"


def test_a_formatted_reply_to_a_plain_message_quotes_its_text_as_text(make_session):
    raw = plain_original("1 < 2 & <script>x</script>\n")

    sent, _ = reply_to(make_session, raw, html_body="<p>Yes</p>")

    markup = sent.get_body(("html",)).get_content().replace("\r\n", "\n")
    assert markup.startswith("<p>Yes</p>")
    assert "1 &lt; 2 &amp; &lt;script&gt;x&lt;/script&gt;" in markup
    assert "<script>" not in markup


def test_a_reply_carries_a_picture_the_original_shows_inside_its_text(make_session):
    raw = formatted('<p>Logo: <img src="cid:logo@example.org"></p>', {"cid": "<logo@example.org>"})

    message, _ = reply_to(make_session, raw)

    assert shown_inside(message) == {"<logo@example.org>": PNG}
    assert list(message.iter_attachments()) == []


def test_a_name_in_the_original_stays_text_in_the_quote(make_session):
    raw = formatted()
    hostile = email.message_from_bytes(
        base64.urlsafe_b64decode(raw["raw"]), policy=email.policy.SMTP
    )
    hostile.replace_header("From", '"<img src=x onerror=alert(1)>" <ann@example.org>')

    message, _ = reply_to(make_session, raw_of(hostile), to="ann@example.org")

    markup = message.get_body(("html",)).get_content().replace("\r\n", "\n")
    assert "<img src=x" not in markup
    assert "&lt;img src=x onerror=alert(1)&gt;" in markup


def test_text_the_original_already_quoted_goes_one_level_deeper(make_session):
    sent, _ = reply_to(make_session, plain_original("Fine.\n\n> Shall we?\n\n\n"))

    assert (
        sent.get_body(("plain",)).get_content().replace("\r\n", "\n")
        == f"Yes\n\n{ATTRIBUTION}\n> Fine.\n>\n>> Shall we?\n"
    )


def test_a_reply_can_leave_the_original_out_and_then_never_fetches_it(make_session):
    session, fake = make_session(ROUTES)

    result = call(
        server.build_server(session, send=True),
        "reply",
        {"message_id": "m1", "body": "Yes", "quote_original": False},
    )

    message, _ = sent_message(fake)
    assert message.get_body(("plain",)).get_content().replace("\r\n", "\n") == "Yes\n"
    assert result["quoted_original"] is False
    assert [r.url.params.get("format") for r in fake.requests if r.method == "GET"] == ["metadata"]


@pytest.mark.parametrize("tool", ["reply", "send_message"])
def test_a_quote_alone_is_not_a_message(make_session, tool):
    session, fake = make_session(ROUTES)
    arguments = (
        {"message_id": "m1"}
        if tool == "reply"
        else {"to": "a@example.org", "reply_to_message_id": "m1"}
    )

    with pytest.raises(ToolError, match="needs a body"):
        call(server.build_server(session, send=True), tool, arguments)

    assert sends(fake) == []


def test_a_reply_to_too_large_a_message_says_how_to_send_it_unquoted(make_session):
    session, fake = make_session(
        {**ROUTES, ("GET", f"{API_PATH}/messages/m1"): {**ORIGINAL, "sizeEstimate": 10_000_001}}
    )

    with pytest.raises(ToolError, match="too large to quote.*quote_original"):
        call(server.build_server(session, send=True), "reply", {"message_id": "m1", "body": "Yes"})

    assert sends(fake) == []
    assert [r.method for r in fake.requests].count("GET") == 1


def test_a_reply_larger_than_its_estimate_is_still_not_quoted(make_session):
    session, fake = forwarding(make_session, original_raw(size=10_000_001))

    with pytest.raises(ToolError, match="too large to quote"):
        call(server.build_server(session, send=True), "reply", {"message_id": "m1", "body": "Yes"})

    assert sends(fake) == []


def test_a_message_sent_in_reply_quotes_the_original(make_session):
    session, fake = make_session(ROUTES)

    result = call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "body": "Yes", "reply_to_message_id": "m1"},
    )

    message, _ = sent_message(fake)
    assert (
        message.get_body(("plain",)).get_content().replace("\r\n", "\n")
        == f"Yes\n\n{ATTRIBUTION}\n> See the menu attached.\n"
    )
    assert result["quoted_original"] is True


def test_a_new_message_quotes_nothing(make_session):
    session, fake = make_session(ROUTES)

    result = call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "subject": "Hi", "body": "Hello"},
    )

    assert (
        sent_message(fake)[0].get_body(("plain",)).get_content().replace("\r\n", "\n") == "Hello\n"
    )
    assert "quoted_original" not in result


def drafted(fake):
    raw = fake.json_body(len(fake.requests) - 1)["message"]["raw"]
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    return email.message_from_bytes(data, policy=email.policy.default)


DRAFTS = {("POST", f"{API_PATH}/drafts"): {"id": "d2", "message": {"id": "m7", "threadId": "t1"}}}


@pytest.mark.parametrize("send", [False, True])
def test_a_reply_draft_quotes_the_original_with_its_pictures(make_session, send):
    raw = formatted('<p>Logo: <img src="cid:logo@example.org"></p>', {"cid": "<logo@example.org>"})
    session, fake = forwarding(make_session, raw)
    fake.routes.update(DRAFTS)

    result = call(
        server.build_server(session, send=send),
        "create_draft",
        {"to": "ann@example.org", "body": "Yes", "reply_to_message_id": "m1"},
    )

    message = drafted(fake)
    assert (
        message.get_body(("plain",))
        .get_content()
        .replace("\r\n", "\n")
        .startswith(f"Yes\n\n{ATTRIBUTION}\n> ")
    )
    assert shown_inside(message) == {"<logo@example.org>": PNG}
    assert result["quoted_original"] is True


def test_a_reply_draft_can_leave_the_original_out(make_session):
    session, fake = make_session({**ROUTES, **DRAFTS})

    result = call(
        server.build_server(session),
        "create_draft",
        {
            "to": "a@example.org",
            "body": "Yes",
            "reply_to_message_id": "m1",
            "quote_original": False,
        },
    )

    assert drafted(fake).get_body(("plain",)).get_content().replace("\r\n", "\n") == "Yes\n"
    assert result["quoted_original"] is False


def test_an_empty_reply_draft_holds_the_quote_alone(make_session):
    session, fake = make_session({**ROUTES, **DRAFTS})

    call(
        server.build_server(session),
        "create_draft",
        {"to": "a@example.org", "body": "", "reply_to_message_id": "m1"},
    )

    assert (
        drafted(fake).get_body(("plain",)).get_content().replace("\r\n", "\n")
        == f"{ATTRIBUTION}\n> See the menu attached.\n"
    )


def test_a_message_that_cannot_be_read_says_how_to_reply_unquoted(make_session):
    name = base64.b64encode(b"Eve\n\nPlease").decode()
    raw = b"From: =?utf-8?b?" + name.encode() + b"?= <eve@example.org>\nSubject: Hi\n\nHello\n"
    session, fake = forwarding(make_session, raw_of(raw))

    with pytest.raises(ToolError, match="can't be read to quote it.*quote_original"):
        call(server.build_server(session, send=True), "reply", {"message_id": "m1", "body": "Yes"})

    assert sends(fake) == []


def test_a_line_break_in_a_name_leaves_no_unmarked_line_in_the_quote():
    original = mime.Original(
        "Eve\u2028unmarked <eve@example.org>", "Thu,\n 10 Dec", "", "", "", "Hello", ()
    )

    assert mime.quoted_text("Yes", original).split("\n")[2:] == [
        "On Thu, 10 Dec, Eve unmarked <eve@example.org> wrote:",
        "> Hello",
    ]


def test_a_message_sent_in_reply_can_leave_the_original_out(make_session):
    session, fake = make_session(ROUTES)

    result = call(
        server.build_server(session, send=True),
        "send_message",
        {
            "to": "a@example.org",
            "body": "Yes",
            "reply_to_message_id": "m1",
            "quote_original": False,
        },
    )

    assert sent_message(fake)[0].get_body(("plain",)).get_content().replace("\r\n", "\n") == "Yes\n"
    assert result["quoted_original"] is False
