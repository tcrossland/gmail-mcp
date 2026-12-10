"""Checks the writing tools make before they fetch or send, and what their results list."""

import base64
import email
import email.policy
from email.message import EmailMessage

import pytest
from conftest import API_PATH
from mcp.server.mcpserver.exceptions import ToolError
from test_new_attachments import MAILBOX, given
from test_send import DRAFTS, ROUTES, call, formatted, forwarding, plain_original, raw_of, sends

from gmail_mcp import gmail, server

FROM_MAILBOX = [{"message_id": "m5", "part_id": "1"}]
SEND_AS = ("GET", f"{API_PATH}/settings/sendAs")
SIGNED = {SEND_AS: {"sendAs": [{"sendAsEmail": "me@example.com", "signature": "<b>Me</b>"}]}}
ENCODED_WORD = "=?utf-8?b?aW52b2ljZS5wZGY=?="


def with_picture(picture: bytes) -> dict:
    """A message whose HTML shows one picture of these bytes."""
    message = EmailMessage(policy=email.policy.SMTP)
    message["From"] = "Ann Other <ann@example.org>"
    message["To"] = "me@example.com"
    message["Subject"] = "Lunch"
    message["Date"] = "Thu, 10 Dec 2026 09:00:00 +0000"
    message.set_content("See the logo.")
    message.add_alternative('<p><img src="cid:logo"></p>', subtype="html")
    message.get_payload()[-1].add_related(picture, maintype="image", subtype="png", cid="<logo>")
    return raw_of(message)


def fetched(fake) -> list[str]:
    """What was read from the mailbox for a file or a signature."""
    return [p for p in fake.paths() if "/messages/m5" in p or "/settings/sendAs" in p]


# One limit on a reply's files and its quoted original together.


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("reply", {"message_id": "m1", "body": "Yes"}),
        ("send_message", {"to": "a@example.org", "body": "Yes", "reply_to_message_id": "m1"}),
        ("create_draft", {"to": "a@example.org", "body": "Yes", "reply_to_message_id": "m1"}),
    ],
)
def test_files_and_a_quoted_original_share_one_limit(make_session, monkeypatch, tool, arguments):
    monkeypatch.setattr(gmail, "MAX_FORWARD_BYTES", 3000)
    session, fake = forwarding(make_session, with_picture(b"p" * 1500))
    fake.routes.update(DRAFTS)
    mcp_server = server.build_server(session, send=True)
    files = {"attachments": [given(b"f" * 2000)]}  # each is under the limit on its own

    with pytest.raises(ToolError, match="together.*quote_original false"):
        call(mcp_server, tool, arguments | files)
    assert not [p for p in fake.paths() if p.startswith("POST") and p != "POST /token"]

    result = call(mcp_server, tool, arguments | files | {"quote_original": False})
    assert result["attachments"] == ["notes.csv"]


def test_the_quoted_text_counts_towards_the_limit(make_session, monkeypatch):
    monkeypatch.setattr(gmail, "MAX_FORWARD_BYTES", 3000)
    session, fake = forwarding(make_session, plain_original("word " * 400))

    with pytest.raises(ToolError, match="together"):
        call(
            server.build_server(session, send=True),
            "reply",
            {"message_id": "m1", "body": "Yes", "attachments": [given(b"f" * 2000)]},
        )

    assert sends(fake) == []


def test_the_quoted_html_counts_towards_the_limit(make_session, monkeypatch):
    monkeypatch.setattr(gmail, "MAX_FORWARD_BYTES", 3000)
    session, fake = forwarding(make_session, formatted("<p>" + "word " * 300 + "</p>", plain="w"))

    with pytest.raises(ToolError, match="together"):
        call(
            server.build_server(session, send=True),
            "reply",
            {"message_id": "m1", "body": "Yes", "attachments": [given(b"f" * 1400)]},
        )

    assert sends(fake) == []


# A bad address, subject or reply id is refused before anything is fetched for the message.


@pytest.mark.parametrize(
    ("tool", "arguments", "says"),
    [
        ("send_message", {"to": "a@example.org", "body": "x", "cc": "no-at"}, "Cc"),
        ("send_message", {"to": "a@example.org", "body": "x", "bcc": "no-at"}, "Bcc"),
        ("send_message", {"to": "no-at", "body": "x"}, "To"),
        ("send_message", {"to": "a@example.org", "body": "x", "subject": "a\nb"}, "Subject"),
        ("create_draft", {"to": "a@example.org", "body": "x", "cc": "no-at"}, "Cc"),
        ("create_draft", {"to": "a@example.org", "body": "x", "subject": "a\rb"}, "Subject"),
        (
            "create_draft",
            {"to": "a@example.org", "body": "x", "reply_to_message_id": "../m1"},
            "id",
        ),
        ("reply", {"message_id": "m1", "body": "x", "cc": "no-at"}, "Cc"),
        ("reply", {"message_id": "m1", "body": "x", "to": "no-at"}, "To"),
    ],
)
def test_a_message_that_cannot_go_is_refused_before_a_file_or_signature_is_read(
    make_session, tool, arguments, says
):
    session, fake = make_session({**ROUTES, **MAILBOX, **SIGNED})

    with pytest.raises(ToolError, match=says):
        call(
            server.build_server(session, send=True),
            tool,
            arguments | {"attachments": FROM_MAILBOX, "include_signature": True},
        )

    assert fetched(fake) == []
    assert sends(fake) == []


@pytest.mark.parametrize(
    ("tool", "arguments", "says"),
    [
        ("forward", {"message_id": "m1", "to": "a@example.org", "cc": "no-at"}, "Cc"),
        ("forward", {"message_id": "m1", "to": "no-at"}, "To"),
        (
            "update_draft",
            {"draft_id": "d1", "to": "a@example.org", "body": "x", "bcc": "no"},
            "Bcc",
        ),
        (
            "update_draft",
            {"draft_id": "d1", "to": "a@example.org", "body": "x", "subject": "a\nb"},
            "Subject",
        ),
    ],
)
def test_a_forward_or_an_update_is_refused_before_the_signature_is_read(
    make_session, tool, arguments, says
):
    session, fake = make_session({**ROUTES, **SIGNED})

    with pytest.raises(ToolError, match=says):
        call(
            server.build_server(session, manage=True, send=True),
            tool,
            arguments | {"include_signature": True},
        )

    assert fetched(fake) == []
    assert [p for p in fake.paths() if p.startswith(("POST", "PUT")) and p != "POST /token"] == []


# A forward of a message that can't be read says so.


def test_a_message_that_cannot_be_read_says_to_forward_it_from_gmail(make_session):
    name = base64.b64encode(b"Eve\n\nPlease").decode()
    raw = b"From: =?utf-8?b?" + name.encode() + b"?= <eve@example.org>\nSubject: Hi\n\nHello\n"
    session, fake = forwarding(make_session, raw_of(raw))

    with pytest.raises(ToolError, match="can't be read to forward it: forward it from Gmail"):
        call(
            server.build_server(session, send=True),
            "forward",
            {"message_id": "m1", "to": "a@example.org"},
        )

    assert sends(fake) == []


# An attachment name written as an encoded word.


@pytest.mark.parametrize(
    "name",
    [
        ENCODED_WORD,
        "=?UTF-8?Q?invoice=2Epdf?=",
        f"a {ENCODED_WORD} b",
        "=?iso-8859-1?q?x?=.pdf",
        "=?utf-8?q?in voice.exe?=",
        "=??q?x.exe?=",
        "=?utf-8?q?inv =E2=80=AEfdp.exe?=",
    ],
)
def test_a_name_given_as_an_encoded_word_is_refused(make_session, name):
    session, fake = make_session(ROUTES)

    with pytest.raises(ToolError, match="encoded word.*filename"):
        call(
            server.build_server(session, send=True),
            "send_message",
            {"to": "a@example.org", "body": "x", "attachments": [given(b"data", name)]},
        )

    assert sends(fake) == []


def test_a_name_too_long_to_check_quickly_is_refused(make_session):
    session, fake = make_session(ROUTES)
    mcp_server = server.build_server(session, send=True)
    message = {"to": "a@example.org", "body": "x"}

    for name in ("=??q? " * 20_000, "a" * 256):  # the first would take seconds to search
        with pytest.raises(ToolError, match="255 characters.*filename"):
            call(mcp_server, "send_message", message | {"attachments": [given(b"d", name)]})
    assert sends(fake) == []

    longest = "a" * 251 + ".pdf"
    result = call(mcp_server, "send_message", message | {"attachments": [given(b"d", longest)]})
    assert result["attachments"] == [longest]


def test_a_mailbox_file_named_as_an_encoded_word_needs_another_name(make_session):
    source = {"id": "m5", "payload": {"parts": [{**part_of(MAILBOX), "filename": ENCODED_WORD}]}}
    session, fake = make_session({**ROUTES, **MAILBOX, ("GET", f"{API_PATH}/messages/m5"): source})
    mcp_server = server.build_server(session, send=True)
    message = {"to": "a@example.org", "body": "x"}

    with pytest.raises(ToolError, match="encoded word.*filename"):
        call(mcp_server, "send_message", message | {"attachments": FROM_MAILBOX})
    assert sends(fake) == []

    renamed = [{**FROM_MAILBOX[0], "filename": "invoice.pdf"}]
    result = call(mcp_server, "send_message", message | {"attachments": renamed})
    assert result["attachments"] == ["invoice.pdf"]


def part_of(mailbox: dict) -> dict:
    return mailbox[("GET", f"{API_PATH}/messages/m5")]["payload"]["parts"][0]


@pytest.mark.parametrize("name", ["=?.pdf", "a=?b?=c.txt", "what?=.pdf", "=?utf-8?x?abc?=.pdf"])
def test_a_name_that_only_resembles_an_encoded_word_is_kept(make_session, name):
    session, _ = make_session(ROUTES)
    result = call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "body": "x", "attachments": [given(b"data", name)]},
    )
    assert result["attachments"] == [name]


# quote_original with a draft_id.


@pytest.mark.parametrize("quote", [True, False])
def test_a_draft_is_not_sent_when_quote_original_is_given_with_it(make_session, quote):
    session, fake = make_session(ROUTES, alias="work")

    with pytest.raises(ToolError, match=r"\[work\] give draft_id alone"):
        call(
            server.build_server(session, send=True),
            "send_message",
            {"draft_id": "d1", "quote_original": quote},
        )

    assert sends(fake) == []


def test_a_reply_sent_without_saying_still_quotes(make_session):
    session, _ = make_session(ROUTES)
    result = call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "body": "Yes", "reply_to_message_id": "m1"},
    )
    assert result["quoted_original"] is True


# The pictures a quoting reply carried.


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("reply", {"message_id": "m1", "body": "Yes"}),
        ("send_message", {"to": "a@example.org", "body": "Yes", "reply_to_message_id": "m1"}),
        ("create_draft", {"to": "a@example.org", "body": "Yes", "reply_to_message_id": "m1"}),
    ],
)
def test_a_quoting_reply_lists_the_pictures_it_carried(make_session, tool, arguments):
    raw = formatted(
        '<img src="cid:a"> <img src="cid:b">',
        {"cid": "<a>", "filename": "logo.png"},
        {"cid": "<b>"},
    )
    session, fake = forwarding(make_session, raw)
    fake.routes.update(DRAFTS)
    mcp_server = server.build_server(session, send=True)

    assert call(mcp_server, tool, arguments)["inline_pictures"] == ["logo.png", "(no name)"]
    assert "inline_pictures" not in call(mcp_server, tool, arguments | {"quote_original": False})


def test_a_quoting_reply_to_plain_text_lists_no_pictures(make_session):
    session, _ = forwarding(make_session, plain_original("Shall we?"))
    result = call(server.build_server(session, send=True), "reply", {"message_id": "m1"} | BODY)
    assert result["inline_pictures"] == []


BODY = {"body": "Yes"}
