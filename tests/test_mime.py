import base64
import email
import email.policy

import pytest
from conftest import b64

from gmail_mcp import mime


def decode(raw: str) -> email.message.EmailMessage:
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    return email.message_from_bytes(data, policy=email.policy.default)


def test_raw_message_carries_from_to_subject_and_body():
    raw = mime.build_raw_message(
        "me@example.com",
        ["A <a@example.org>"],
        "Hello",
        "Body text",
        cc=["c@example.org"],
        in_reply_to="<m1@x>",
        references="<m0@x> <m1@x>",
    )
    message = decode(raw)

    assert message["From"] == "me@example.com"
    assert message["To"] == "A <a@example.org>"
    assert message["Cc"] == "c@example.org"
    assert message["Subject"] == "Hello"
    assert message["In-Reply-To"] == "<m1@x>"
    assert message.get_content().strip() == "Body text"


@pytest.mark.parametrize(
    ("field", "kwargs"),
    [
        ("Subject", {"subject": "Hi\r\nBcc: evil@example.net"}),
        ("To", {"to": ["a@example.org\nBcc: evil@example.net"]}),
    ],
)
def test_line_breaks_in_headers_are_refused(field, kwargs):
    args = {"to": ["a@example.org"], "subject": "Hi", **kwargs}
    with pytest.raises(mime.DraftError, match=field):
        mime.build_raw_message("me@example.com", args["to"], args["subject"], "body")


def test_address_without_at_sign_is_refused():
    with pytest.raises(mime.DraftError, match="without @"):
        mime.build_raw_message("me@example.com", ["not-an-address"], "Hi", "body")


def test_draft_needs_a_recipient():
    with pytest.raises(mime.DraftError, match="at least one"):
        mime.build_raw_message("me@example.com", [], "Hi", "body")


def test_reply_subject_adds_re_once():
    assert mime.reply_subject("Plans") == "Re: Plans"
    assert mime.reply_subject("RE: Plans") == "RE: Plans"


def part(mime_type, text, charset="utf-8", filename=""):
    return {
        "mimeType": mime_type,
        "filename": filename,
        "headers": [{"name": "Content-Type", "value": f"{mime_type}; charset={charset}"}],
        "body": {
            "data": base64.urlsafe_b64encode(text.encode(charset)).decode().rstrip("="),
            "size": len(text),
        },
    }


def test_body_prefers_plain_text_and_lists_attachments():
    payload = {
        "mimeType": "multipart/mixed",
        "parts": [
            {
                "mimeType": "multipart/alternative",
                "parts": [
                    part("text/plain", "Plain version"),
                    part("text/html", "<p>HTML version</p>"),
                ],
            },
            part("application/pdf", "%PDF", filename="invoice.pdf"),
        ],
    }

    body = mime.body_text(payload)

    assert body["text"] == "Plain version"
    assert body["attachments"] == [
        {"part_id": None, "filename": "invoice.pdf", "mime_type": "application/pdf", "size": 4}
    ]


def test_body_falls_back_to_html_without_scripts():
    payload = part("text/html", "<style>x{}</style><p>Hello</p><script>bad()</script><p>World</p>")
    assert mime.body_text(payload)["text"] == "Hello\nWorld"


@pytest.mark.parametrize(
    "markup",
    [
        "<html><head><title>Offer</title><body><p>Hello</p></body></html>",
        "<head><title>Offer</title><meta charset=utf-8><p>Hello</p>",
        "<html><head><style>p{}</style><title>Offer</title></head><body><p>Hello</p></body></html>",
    ],
)
def test_html_body_is_read_whether_or_not_the_head_is_closed(markup):
    assert mime.body_text(part("text/html", markup))["text"] == "Hello"


def test_body_decodes_declared_charset():
    payload = part("text/plain", "café", charset="iso-8859-1")
    assert mime.body_text(payload)["text"] == "café"


def test_long_body_is_truncated_and_says_so():
    payload = {"mimeType": "text/plain", "body": {"data": b64("x" * 50)}}
    body = mime.body_text(payload, limit=10)
    assert body == {"text": "x" * 10, "truncated": True, "attachments": []}


@pytest.mark.parametrize("char", ["\x0b", "\x0c", "\x85", " ", "\x00"])
def test_other_line_separators_and_nul_are_refused_in_headers(char):
    with pytest.raises(mime.DraftError, match="Subject"):
        mime.build_raw_message("me@example.com", ["a@example.org"], f"Hi{char}there", "body")


def test_charset_that_fails_to_decode_falls_back_instead_of_failing():
    payload = part("text/plain", "plain ascii")
    payload["headers"] = [{"name": "Content-Type", "value": "text/plain; charset=idna"}]
    payload["body"]["data"] = b64("x" * 70)  # a label too long for idna

    assert mime.body_text(payload)["text"] == "x" * 70


@pytest.mark.parametrize("value", ["a@example.com, b@example.com", "Smith, John <j@example.com>"])
def test_a_comma_in_one_address_entry_is_refused_with_what_to_do(value):
    with pytest.raises(mime.DraftError, match="own list entry"):
        mime.build_raw_message("me@example.com", [value], "s", "b")


def test_a_quoted_name_with_a_comma_is_one_address():
    raw = mime.build_raw_message("me@example.com", ['"Smith, John" <j@example.com>'], "s", "b")
    assert b'To: "Smith, John" <j@example.com>' in base64.urlsafe_b64decode(raw)


def from_header(name):
    raw = mime.build_raw_message("me@example.com", ["a@example.org"], "Hi", "x", from_name=name)
    return decode(raw)["From"]


def test_a_sender_name_goes_in_from_beside_the_address():
    assert str(from_header("Ada Example")) == "Ada Example <me@example.com>"


@pytest.mark.parametrize("name", ["Example, Ada", "José Ñandú", 'Tom "TC" C', "a@b <x@evil.org>"])
def test_an_awkward_sender_name_still_gives_one_sender_at_this_address(name):
    (sender,) = from_header(name).addresses
    assert (sender.display_name, sender.addr_spec) == (name, "me@example.com")


def test_a_sender_name_with_a_line_break_is_refused():
    with pytest.raises(mime.DraftError, match="From"):
        from_header("Tom\r\nBcc: x@evil.org")


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ("Ada Example <me@example.com>", "Ada Example"),
        ("  Ada Example   <ME@Example.com>", "Ada Example"),
        ("Ada\r\n Example\r\n <me@example.com>", "Ada Example"),
        ('"Example, Ada" <me@example.com>', "Example, Ada"),
        ("=?UTF-8?B?Sm9zw6kgw5FhbmTDug==?= <me@example.com>", "José Ñandú"),
        ('"Ada <x@evil.org>" <me@example.com>', "Ada <x@evil.org>"),
        ("me@example.com", ""),
        ("Ada Example <other@example.org>", ""),
        ("Ada Example <me@example.com>, Other <other@example.org>", ""),
        ("Ada Example <me@example.com>\r\nBcc: x@evil.org", ""),
        ("=?UTF-8?B?QWRhDQpCY2M6IHhAZXZpbC5vcmc=?= <me@example.com>", ""),
        ("Ada \u202eelpmaxE <me@example.com>", ""),
        ("", ""),
        (None, ""),
        (7, ""),
    ],
)
def test_own_name_reads_the_name_beside_this_address_alone(header, name):
    assert mime.own_name(header, "me@example.com") == name


def test_a_name_that_reverses_the_text_after_it_is_not_usable():
    assert not mime.usable_sender_name("Ada \u202eelpmaxE", "me@example.com")
    assert mime.usable_sender_name("علی\u200cرضا", "me@example.com"), (
        "a joiner inside a name is fine"
    )
