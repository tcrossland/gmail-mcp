import base64
import email
import email.policy

import pytest
from conftest import b64

from gmail_mcp import mime


def decode(raw: str) -> email.message.EmailMessage:
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    return email.message_from_bytes(data, policy=email.policy.default)


def test_text_alone_gets_an_html_version_that_shows_the_same_lines():
    """Gmail opens a draft with no HTML version as plain text, and wraps it hard on sending."""
    long = " ".join(["word"] * 60)
    message = decode(mime.build_raw_message(["a@example.org"], "Hi", f"{long}\n<b>second</b> line"))

    assert message.get_content_type() == "multipart/alternative"
    plain, markup = (
        message.get_body((kind,)).get_content().replace("\r\n", "\n") for kind in ("plain", "html")
    )
    assert plain.strip() == f"{long}\n<b>second</b> line"
    assert markup.strip() == f"{long}<br>&lt;b&gt;second&lt;/b&gt; line"


def test_text_as_html_keeps_indentation_columns_and_tabs():
    text = "def f():\n    return 1\n\tx  y   z\n\n  - item\na b"

    shown = mime.text_as_html(text)

    assert shown == (
        "def f():<br>&nbsp;&nbsp;&nbsp;&nbsp;return 1<br>"
        "&nbsp;&nbsp;&nbsp;&nbsp;x &nbsp;y &nbsp;&nbsp;z<br><br>&nbsp;&nbsp;- item<br>a b"
    )


def test_text_as_html_keeps_a_line_of_spaces_and_an_indent_after_a_crlf():
    assert mime.text_as_html("a\r\n  \r\n  x") == "a\r<br>&nbsp;&nbsp;\r<br>&nbsp;&nbsp;x"


@pytest.mark.parametrize("files", [[], [mime.Attachment("a.txt", "text/plain", b"x")]])
def test_a_message_with_no_body_still_has_an_html_version(files):
    """A draft with a subject alone is one the owner then writes in Gmail."""
    message = decode(mime.build_raw_message(["a@example.org"], "Hi", "", attachments=files))

    assert message.get_body(("html",)) is not None
    assert message.get_body(("plain",)).get_content().strip() == ""


def test_an_html_version_that_was_given_is_kept_as_it_is():
    message = decode(
        mime.build_raw_message(["a@example.org"], "Hi", "Hello", html_body="<i>Hello</i>")
    )

    assert message.get_body(("html",)).get_content().strip() == "<i>Hello</i>"


def test_inline_pictures_are_left_out_when_no_html_version_was_given():
    picture = mime.Inline(mime.Attachment("a.png", "image/png", b"png"), "a@example.org")

    message = decode(mime.build_raw_message(["a@example.org"], "Hi", "Hello", inline=[picture]))

    assert [part.get_content_type() for part in message.iter_parts()] == ["text/plain", "text/html"]


def test_raw_message_carries_to_subject_and_body_and_no_from():
    raw = mime.build_raw_message(
        ["A <a@example.org>"],
        "Hello",
        "Body text",
        cc=["c@example.org"],
        in_reply_to="<m1@x>",
        references="<m0@x> <m1@x>",
    )
    message = decode(raw)

    assert message["From"] is None, "Gmail writes From itself"
    assert message["To"] == "A <a@example.org>"
    assert message["Cc"] == "c@example.org"
    assert message["Subject"] == "Hello"
    assert message["In-Reply-To"] == "<m1@x>"
    assert message.get_body(("plain",)).get_content().strip() == "Body text"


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
        mime.build_raw_message(args["to"], args["subject"], "body")


def test_address_without_at_sign_is_refused():
    with pytest.raises(mime.DraftError, match="without @"):
        mime.build_raw_message(["not-an-address"], "Hi", "body")


def test_draft_needs_a_recipient():
    with pytest.raises(mime.DraftError, match="at least one"):
        mime.build_raw_message([], "Hi", "body")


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
        mime.build_raw_message(["a@example.org"], f"Hi{char}there", "body")


def test_a_body_gmail_hands_back_as_utf8_is_read_as_utf8_whatever_its_header_names():
    """Gmail gives a body's bytes in UTF-8 and leaves the sender's Content-Type as it came."""
    payload = part("text/plain", "documentación")
    payload["headers"] = [{"name": "Content-Type", "value": "text/plain; charset=iso-8859-1"}]

    assert mime.body_text(payload)["text"] == "documentación"


def test_a_body_in_an_escape_coded_charset_is_read_in_that_charset():
    """ISO-2022-JP is all ASCII bytes, so it would pass for UTF-8 and read as escapes."""
    payload = part("text/plain", "こんにちは", charset="iso-2022-jp")

    assert mime.body_text(payload)["text"] == "こんにちは"


def test_an_escape_in_a_utf8_body_does_not_send_it_to_the_named_charset():
    """A pasted terminal log holds escapes too; only an ISO-2022 header means escape codes."""
    payload = part("text/plain", "café \x1b[31m")
    payload["headers"] = [{"name": "Content-Type", "value": "text/plain; charset=windows-1252"}]

    assert mime.body_text(payload)["text"] == "café \x1b[31m"


def test_an_iso_2022_body_gmail_handed_back_as_utf8_is_read_as_utf8():
    payload = part("text/plain", "こんにちは")
    payload["headers"] = [{"name": "Content-Type", "value": "text/plain; charset=ISO-2022-JP"}]

    assert mime.body_text(payload)["text"] == "こんにちは"


def test_a_file_is_read_in_the_charset_its_header_names_even_when_its_bytes_are_utf8():
    """Only a body is Gmail's to re-encode: a file's bytes are the sender's own."""
    file = part("text/csv", "Ã³", charset="iso-8859-1", filename="a.csv")
    as_utf8 = base64.urlsafe_b64encode("ó".encode()).decode()  # the same bytes as Ã³ in Latin-1

    assert mime.decode_text(file, as_utf8) == "Ã³"


def test_an_html_body_is_read_as_utf8_whatever_its_header_names():
    payload = part("text/html", "<p>documentación</p>")
    payload["headers"] = [{"name": "Content-Type", "value": "text/html; charset=windows-1252"}]

    assert mime.body_html(payload)["html"] == "<p>documentación</p>"


@pytest.mark.parametrize(
    ("label", "fields"),
    [
        ("To", {"to": ["Ann <a@bücher.example>"]}),
        ("Cc", {"to": ["a@example.org"], "cc": ["a@bücher.example"]}),
        ("Bcc", {"to": ["a@example.org"], "bcc": ["jürgen@example.org"]}),
        ("From", {"to": ["a@example.org"], "sender": ("Ann", "a@bücher.example")}),
        ("Reply-To", {"to": ["a@example.org"], "reply_to": "a@bücher.example"}),
    ],
)
def test_an_address_outside_ascii_is_refused_by_name(label, fields):
    with pytest.raises(mime.DraftError, match=f"{label} has an address .* outside ASCII"):
        mime.build_raw_message(subject="Hi", body="body", **fields)


def test_a_name_outside_ascii_beside_an_ascii_address_is_written():
    raw = mime.build_raw_message(
        ["Jürgen <j@example.org>"], "Hi", "body", sender=("Zoë", "z@example.org")
    )

    assert raw


def test_charset_that_fails_to_decode_falls_back_instead_of_failing():
    payload = part("text/plain", "plain ascii")
    payload["headers"] = [{"name": "Content-Type", "value": "text/plain; charset=idna"}]
    payload["body"]["data"] = b64("x" * 70)  # a label too long for idna

    assert mime.body_text(payload)["text"] == "x" * 70


@pytest.mark.parametrize("value", ["a@example.com, b@example.com", "Smith, John <j@example.com>"])
def test_a_comma_in_one_address_entry_is_refused_with_what_to_do(value):
    with pytest.raises(mime.DraftError, match="own list entry"):
        mime.build_raw_message([value], "s", "b")


def test_a_quoted_name_with_a_comma_is_one_address():
    raw = mime.build_raw_message(['"Smith, John" <j@example.com>'], "s", "b")
    assert b'To: "Smith, John" <j@example.com>' in base64.urlsafe_b64decode(raw)


@pytest.mark.parametrize(
    ("header", "shown"),
    [
        ("Ada Example <me@example.com>", "Ada Example <me@example.com>"),
        ("Ada\r\n Example\r\n <me@example.com>", "Ada Example <me@example.com>"),
        ('"Example, Ada" <me@example.com>', '"Example, Ada" <me@example.com>'),
        ("=?UTF-8?B?Wm/DqyBFeGFtcGxl?= <me@example.com>", "Zoë Example <me@example.com>"),
        ("me@example.com", "me@example.com"),
        ("", ""),
        ("   ", ""),
        (None, ""),
        (7, ""),
    ],
)
def test_a_sender_is_shown_on_one_line_with_its_name_decoded(header, shown):
    assert mime.sender_shown(header) == shown
