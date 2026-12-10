"""The mailbox's Gmail signature on outgoing mail and drafts, when a call asks for it."""

import base64
import email
import email.policy

import pytest
from conftest import API_PATH
from mcp.server.mcpserver.exceptions import ToolError
from test_send import ATTRIBUTION, ROUTES, call, sends, sent_message

from gmail_mcp import gmail, mime, server

SIGNATURE = '<div>Ada Example<br><a href="https://example.com">example.com</a></div>'
SIGNED_OFF = "-- \nAda Example\nexample.com"
SETTINGS = ("GET", f"{API_PATH}/settings/sendAs")
DRAFT = {"id": "d2", "message": {"id": "m7", "threadId": "t1"}}


def settings(signature=SIGNATURE):
    mine = {"sendAsEmail": "Me@Example.com", "signature": signature}
    return {SETTINGS: {"sendAs": [{"sendAsEmail": "other@example.com", "signature": "x"}, mine]}}


def text_of(message) -> str:
    return message.get_body(("plain",)).get_content().replace("\r\n", "\n")


def html_of(message) -> str:
    return message.get_body(("html",)).get_content().replace("\r\n", "\n")


def drafted(fake):
    raw = fake.json_body(len(fake.requests) - 1)["message"]["raw"]
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    return email.message_from_bytes(data, policy=email.policy.default)


def test_a_signed_message_carries_the_signature_in_both_versions(make_session):
    session, fake = make_session({**ROUTES, **settings()})

    result = call(
        server.build_server(session, send=True),
        "send_message",
        {
            "to": "a@example.org",
            "subject": "Hi",
            "body": "Hello <there>",
            "include_signature": True,
        },
    )

    message, _ = sent_message(fake)
    assert text_of(message) == f"Hello <there>\n\n{SIGNED_OFF}\n"
    assert html_of(message).strip() == (
        f'Hello &lt;there&gt;<br><div class="gmail_signature">{SIGNATURE}</div>'
    )
    assert result["signature_included"] is True


def test_nothing_is_signed_and_no_setting_is_read_unless_asked(make_session):
    session, fake = make_session({**ROUTES, **settings()})

    result = call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "subject": "Hi", "body": "Hello"},
    )

    assert text_of(sent_message(fake)[0]) == "Hello\n"
    assert "signature_included" not in result
    assert not [p for p in fake.paths() if p.endswith("/settings/sendAs")]


@pytest.mark.parametrize("signature", ["", "<div><br></div>", None])
def test_a_mailbox_with_no_signature_sends_without_one_and_says_so(make_session, signature):
    session, fake = make_session({**ROUTES, **settings(signature)})

    result = call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "subject": "Hi", "body": "Hello", "include_signature": True},
    )

    message, _ = sent_message(fake)
    assert text_of(message) == "Hello\n"
    assert message.get_body(("html",)) is None
    assert result["signature_included"] is False


def test_a_signature_goes_before_the_quoted_original(make_session):
    session, fake = make_session({**ROUTES, **settings()})

    call(
        server.build_server(session, send=True),
        "reply",
        {"message_id": "m1", "body": "Yes", "include_signature": True},
    )

    message, _ = sent_message(fake)
    assert text_of(message).startswith(f"Yes\n\n{SIGNED_OFF}\n\n{ATTRIBUTION}\n> ")
    markup = html_of(message)
    assert markup.index("gmail_signature") < markup.index("<blockquote")


def test_a_signature_goes_before_the_forwarded_original(make_session):
    session, fake = make_session({**ROUTES, **settings()})

    result = call(
        server.build_server(session, send=True),
        "forward",
        {"message_id": "m1", "to": "a@example.org", "body": "FYI", "include_signature": True},
    )

    message, _ = sent_message(fake)
    assert text_of(message).startswith(f"FYI\n\n{SIGNED_OFF}\n\n---------- Forwarded message")
    assert result["signature_included"] is True


@pytest.mark.parametrize("tool", ["send_message", "reply"])
def test_a_signature_alone_is_not_a_message(make_session, tool):
    session, fake = make_session({**ROUTES, **settings()})
    arguments = {"message_id": "m1"} if tool == "reply" else {"to": "a@example.org", "subject": "x"}

    with pytest.raises(ToolError, match="needs a body"):
        call(server.build_server(session, send=True), tool, arguments | {"include_signature": True})

    assert sends(fake) == []


def test_a_draft_can_be_signed_when_made_and_when_replaced(make_session):
    old = {
        "id": "d2",
        "message": {
            "id": "m7",
            "threadId": "t1",
            "payload": {
                "mimeType": "text/plain",
                "headers": [{"name": "From", "value": "me@example.com"}],
                "body": {},
            },
        },
    }
    routes = {
        **settings(),
        ("POST", f"{API_PATH}/drafts"): DRAFT,
        ("GET", f"{API_PATH}/drafts/d2"): old,
        ("PUT", f"{API_PATH}/drafts/d2"): DRAFT,
    }
    session, fake = make_session(routes)
    tools = server.build_server(session, manage=True)

    made = call(
        tools, "create_draft", {"to": "a@example.org", "body": "One", "include_signature": True}
    )
    first = text_of(drafted(fake))
    changed = call(
        tools,
        "update_draft",
        {"draft_id": "d2", "to": "a@example.org", "body": "Two", "include_signature": True},
    )

    assert first == f"One\n\n{SIGNED_OFF}\n"
    assert text_of(drafted(fake)) == f"Two\n\n{SIGNED_OFF}\n"
    assert made["signature_included"] is changed["signature_included"] is True


def test_a_draft_id_with_a_signature_asked_for_is_refused(make_session):
    session, fake = make_session({**ROUTES, **settings()})

    with pytest.raises(ToolError, match="draft_id alone"):
        call(
            server.build_server(session, send=True),
            "send_message",
            {"draft_id": "d1", "include_signature": True},
        )

    assert sends(fake) == []


def test_a_formatted_body_keeps_its_markup_before_the_signature():
    text, markup = mime.signed("", "<p>Hi <b>all</b></p>", SIGNATURE)

    assert text == f"Hi all\n\n{SIGNED_OFF}"
    assert markup == f'<p>Hi <b>all</b></p><br><div class="gmail_signature">{SIGNATURE}</div>'


def test_a_signature_that_is_only_a_picture_counts(make_session):
    session, _ = make_session(settings('<img src="https://example.com/logo.png">'))

    assert gmail.signature(session)


def test_a_message_sent_in_reply_is_signed_and_says_so(make_session):
    session, fake = make_session({**ROUTES, **settings()})

    result = call(
        server.build_server(session, send=True),
        "send_message",
        {
            "to": "a@example.org",
            "body": "Yes",
            "reply_to_message_id": "m1",
            "include_signature": True,
        },
    )

    assert text_of(sent_message(fake)[0]).startswith(f"Yes\n\n{SIGNED_OFF}\n\n{ATTRIBUTION}")
    assert result["signature_included"] is True


def test_a_reply_says_whether_it_was_signed(make_session):
    session, _ = make_session({**ROUTES, **settings()})

    result = call(
        server.build_server(session, send=True),
        "reply",
        {"message_id": "m1", "body": "Yes", "include_signature": True},
    )

    assert result["signature_included"] is True


def test_a_reply_draft_is_signed_before_the_quote(make_session):
    session, fake = make_session({**ROUTES, **settings(), ("POST", f"{API_PATH}/drafts"): DRAFT})

    call(
        server.build_server(session),
        "create_draft",
        {
            "to": "a@example.org",
            "body": "Yes",
            "reply_to_message_id": "m1",
            "include_signature": True,
        },
    )

    assert text_of(drafted(fake)).startswith(f"Yes\n\n{SIGNED_OFF}\n\n{ATTRIBUTION}")


def test_a_signature_that_is_a_picture_alone_adds_nothing_to_the_text():
    text, markup = mime.signed("Hi", None, '<img src="https://example.com/l.png">')

    assert text == "Hi"
    assert markup.startswith("Hi<br>") and "<img" in markup
