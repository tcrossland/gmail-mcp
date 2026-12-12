"""Files attached to new mail and drafts: given in the call, or taken from this mailbox."""

import base64
import email
import email.policy

import anyio
import pytest
from conftest import API_PATH
from mcp.server.mcpserver.exceptions import ToolError
from test_send import ROUTES, call, formatted, forwarding, sends, sent_message

from gmail_mcp import gmail, server

PDF = b"%PDF-1.7\n\x00\x01 not really a pdf \xff\xfe"
NOTES = "café,1\r\n".encode("latin-1")
SOURCE = {
    "id": "m5",
    "payload": {
        "parts": [
            {
                "partId": "1",
                "filename": "menu.pdf",
                "mimeType": "application/pdf",
                "body": {"attachmentId": "a1", "size": len(PDF)},
            }
        ]
    },
}
MAILBOX = {
    ("GET", f"{API_PATH}/messages/m5"): SOURCE,
    ("GET", f"{API_PATH}/messages/m5/attachments/a1"): {
        "size": len(PDF),
        "data": base64.urlsafe_b64encode(PDF).decode(),
    },
    ("POST", f"{API_PATH}/drafts"): {"id": "d2", "message": {"id": "m7", "threadId": "t1"}},
}


def given(data: bytes, name: str = "notes.csv", **more) -> dict:
    return {"filename": name, "content": base64.b64encode(data).decode(), **more}


def files_of(message) -> list[tuple]:
    return [
        (part.get_filename(), part.get_content_type(), part.get_payload(decode=True))
        for part in message.iter_attachments()
    ]


def drafted(fake):
    raw = fake.json_body(len(fake.requests) - 1)["message"]["raw"]
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    return email.message_from_bytes(data, policy=email.policy.default)


def send(make_session, attachments, **arguments):
    session, fake = make_session({**ROUTES, **MAILBOX})
    result = call(
        server.build_server(session, send=True),
        "send_message",
        {"to": "a@example.org", "subject": "Hi", "body": "Here"}
        | arguments
        | {"attachments": attachments},
    )
    return sent_message(fake)[0], result, fake


def test_a_file_given_in_the_call_goes_byte_for_byte(make_session):
    message, result, _ = send(make_session, [given(NOTES, mime_type="text/csv")])

    assert files_of(message) == [("notes.csv", "text/csv", NOTES)]
    assert result["attachments"] == ["notes.csv"]


def test_a_file_from_this_mailbox_is_fetched_by_the_server(make_session):
    message, result, _ = send(make_session, [{"message_id": "m5", "part_id": "1"}])

    assert files_of(message) == [("menu.pdf", "application/pdf", PDF)]
    assert result["attachments"] == ["menu.pdf"]


def test_both_kinds_go_together_in_the_order_given(make_session):
    both = [{"message_id": "m5", "part_id": "1", "filename": "lunch.pdf"}, given(NOTES)]

    message, _, _ = send(make_session, both)

    assert files_of(message) == [
        ("lunch.pdf", "application/pdf", PDF),
        ("notes.csv", "application/octet-stream", NOTES),
    ]


def test_files_alone_make_a_message(make_session):
    message, _, _ = send(make_session, [given(NOTES)], body="")

    assert [name for name, _, _ in files_of(message)] == ["notes.csv"]


def test_a_reply_carries_files_beside_the_quote(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX})

    result = call(
        server.build_server(session, send=True),
        "reply",
        {"message_id": "m1", "body": "Attached", "attachments": [given(NOTES)]},
    )

    message, _ = sent_message(fake)
    assert files_of(message) == [("notes.csv", "application/octet-stream", NOTES)]
    assert "> See the menu attached." in message.get_body(("plain",)).get_content()
    assert result["attachments"] == ["notes.csv"]


@pytest.mark.parametrize("send_too", [False, True])
def test_a_draft_carries_files_whether_or_not_the_mailbox_sends(make_session, send_too):
    session, fake = make_session({**ROUTES, **MAILBOX})

    result = call(
        server.build_server(session, send=send_too),
        "create_draft",
        {
            "to": "a@example.org",
            "body": "Here",
            "attachments": [{"message_id": "m5", "part_id": "1"}],
        },
    )

    assert files_of(drafted(fake)) == [("menu.pdf", "application/pdf", PDF)]
    assert result["attachments"] == ["menu.pdf"]
    assert sends(fake) == []


@pytest.mark.parametrize(
    ("attachment", "why"),
    [
        ({"filename": "a.txt"}, "either content, or message_id"),
        ({"content": "aGk=", "message_id": "m5", "part_id": "1"}, "either content, or message_id"),
        ({"content": "aGk=", "part_id": "1", "filename": "a.txt"}, "either content, or message_id"),
        ({"content": "aGk="}, "needs a filename"),
        ({"filename": "a.txt", "content": "not base64!"}, "isn't base64"),
        ({"filename": "a.txt", "content": "aGk=aGk="}, "isn't base64"),
        ({"filename": "a.txt", "content": "-_-_"}, "isn't base64"),
        ({"filename": "a.txt", "content": ""}, "content is empty"),
        ({"filename": "a.txt", "content": " \n"}, "content is empty"),
        ({"filename": "   ", "content": "aGk="}, "needs a filename"),
        ({"filename": "a.txt\u202egnp.exe", "content": "aGk="}, "direction marks"),
        ({"filename": "a\x01.txt", "content": "aGk="}, "control characters"),
        ({"filename": "a.txt", "content": "sha256:" + "0" * 64 + ":/tmp/a.txt"}, "the file itself"),
        ({"message_id": "m5", "part_id": "9"}, "no attachment with part id 9"),
        ({"message_id": "../m5", "part_id": "1"}, "not a Gmail id"),
        ({"message_id": "m5"}, "not a part id"),
        ({"filename": "a\r\nBcc: x@example.org", "content": "aGk="}, "attachment's name"),
    ],
)
def test_a_bad_attachment_is_refused_and_nothing_is_sent(make_session, attachment, why):
    session, fake = make_session({**ROUTES, **MAILBOX})

    with pytest.raises(ToolError, match=why):
        call(
            server.build_server(session, send=True),
            "send_message",
            {"to": "a@example.org", "subject": "Hi", "body": "x", "attachments": [attachment]},
        )

    assert sends(fake) == []


def test_too_many_files_are_refused_before_any_is_fetched(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX})
    many = [{"message_id": "m5", "part_id": "1"}] * (gmail.MAX_NEW_ATTACHMENTS + 1)

    with pytest.raises(gmail.GmailError, match="at most 20"):
        gmail.send_message(session, ["a@example.org"], "Hi", "x", attachments=many)

    assert not [r for r in fake.requests if r.method == "GET"]


def test_files_over_the_limit_together_are_refused(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX})
    half = given(b"x" * (gmail.MAX_FORWARD_BYTES // 2 + 1))

    with pytest.raises(gmail.GmailError, match="over 10 MB together"):
        gmail.send_message(session, ["a@example.org"], "Hi", "x", attachments=[half, half])

    assert sends(fake) == []


def test_a_type_that_is_not_one_file_goes_as_plain_binary(make_session):
    odd = [given(NOTES, mime_type="multipart/mixed"), given(NOTES, "b", mime_type="no slash")]

    message, _, _ = send(make_session, odd)

    assert [kind for _, kind, _ in files_of(message)] == ["application/octet-stream"] * 2


def test_a_draft_id_with_files_is_refused(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX})

    with pytest.raises(ToolError, match="draft_id alone"):
        call(
            server.build_server(session, send=True),
            "send_message",
            {"draft_id": "d1", "attachments": [given(NOTES)]},
        )

    assert sends(fake) == []


def test_the_content_field_is_marked_as_bytes_in_the_schema(make_session):
    session, _ = make_session({})
    tools = {t.name: t for t in anyio.run(server.build_server(session, send=True).list_tools)}

    for name in ("create_draft", "send_message", "reply"):
        fields = tools[name].input_schema["$defs"]["NewAttachment"]["properties"]
        assert fields["content"]["format"] == "byte"
        assert set(fields) == gmail.ATTACHMENT_KEYS


def test_base64_written_over_several_lines_is_read(make_session):
    wrapped = {"filename": "a.txt", "content": "aGVs\nbG8=\n"}

    message, _, _ = send(make_session, [wrapped])

    assert files_of(message) == [("a.txt", "application/octet-stream", b"hello")]


def test_a_field_an_attachment_does_not_have_is_refused(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX})
    misspelt = {"filename": "a.pdf", "content": "aGk=", "mimeType": "application/pdf"}

    with pytest.raises(ToolError):
        call(
            server.build_server(session, send=True),
            "send_message",
            {"to": "a@example.org", "subject": "Hi", "body": "x", "attachments": [misspelt]},
        )

    assert sends(fake) == []


def test_a_type_is_read_whatever_its_case_and_can_replace_the_mailbox_one(make_session):
    files = [
        given(NOTES, mime_type="TEXT/CSV"),
        {"message_id": "m5", "part_id": "1", "mime_type": "application/x-menu"},
    ]

    message, _, _ = send(make_session, files)

    assert [kind for _, kind, _ in files_of(message)] == ["text/csv", "application/x-menu"]


def test_a_text_file_from_the_mailbox_keeps_its_charset(make_session):
    part = {
        "partId": "1",
        "filename": "notes.txt",
        "mimeType": "text/plain",
        "headers": [{"name": "Content-Type", "value": 'text/plain; charset="iso-8859-1"'}],
        "body": {"size": len(NOTES), "data": base64.urlsafe_b64encode(NOTES).decode()},
    }
    routes = {
        **ROUTES,
        ("GET", f"{API_PATH}/messages/m6"): {"id": "m6", "payload": {"parts": [part]}},
    }
    session, fake = make_session(routes)

    call(
        server.build_server(session, send=True),
        "send_message",
        {
            "to": "a@example.org",
            "subject": "Hi",
            "body": "x",
            "attachments": [{"message_id": "m6", "part_id": "1"}],
        },
    )

    sent = next(sent_message(fake)[0].iter_attachments())
    assert sent.get_content_charset() == "iso-8859-1"
    assert sent.get_payload(decode=True) == NOTES


def test_a_file_gmail_returns_empty_is_not_attached(make_session):
    routes = {**ROUTES, **MAILBOX, ("GET", f"{API_PATH}/messages/m5/attachments/a1"): {"size": 5}}
    session, fake = make_session(routes)

    with pytest.raises(gmail.GmailError, match="returned nothing for menu.pdf"):
        gmail.send_message(
            session,
            ["a@example.org"],
            "Hi",
            "x",
            attachments=[{"message_id": "m5", "part_id": "1"}],
        )

    assert sends(fake) == []


def test_a_message_sent_in_reply_carries_its_files(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX})

    result = call(
        server.build_server(session, send=True),
        "send_message",
        {
            "to": "a@example.org",
            "body": "Attached",
            "reply_to_message_id": "m1",
            "attachments": [given(NOTES)],
        },
    )

    assert [name for name, _, _ in files_of(sent_message(fake)[0])] == ["notes.csv"]
    assert result["attachments"] == ["notes.csv"]


def test_a_charset_is_not_carried_onto_a_type_that_is_not_text(make_session):
    part = {
        "partId": "1",
        "filename": "notes.txt",
        "mimeType": "text/plain",
        "headers": [{"name": "Content-Type", "value": "text/plain; charset=iso-8859-1"}],
        "body": {"size": len(NOTES), "data": base64.urlsafe_b64encode(NOTES).decode()},
    }
    message = {"id": "m6", "payload": {"parts": [part]}}
    session, fake = make_session({**ROUTES, ("GET", f"{API_PATH}/messages/m6"): message})
    as_binary = {"message_id": "m6", "part_id": "1", "mime_type": "application/x-notes"}

    gmail.send_message(session, ["a@example.org"], "Hi", "x", attachments=[as_binary])

    assert next(sent_message(fake)[0].iter_attachments()).get_content_charset() is None


# Pictures shown inside the HTML version, as Claude's built-in Gmail connector has them: an
# attachment with inline true, which html_body shows as cid:attN.

PNG = b"\x89PNG\r\n\x1a\n\x00\x01 not really a png \xff"
SHOWN = '<p>Our logo: <img src="cid:att0"></p>'
PICTURE_SOURCE = {
    "id": "m6",
    "payload": {
        "parts": [
            {
                "partId": "2",
                "filename": "chart.png",
                "mimeType": "image/png",
                "body": {"attachmentId": "a2", "size": len(PNG)},
            }
        ]
    },
}
PICTURES = {
    ("GET", f"{API_PATH}/messages/m6"): PICTURE_SOURCE,
    ("GET", f"{API_PATH}/messages/m6/attachments/a2"): {
        "size": len(PNG),
        "data": base64.urlsafe_b64encode(PNG).decode(),
    },
}


def wrote(fake) -> list:
    """The drafts made and the mail sent."""
    paths = (f"{API_PATH}/drafts", f"{API_PATH}/messages/send")
    return [r for r in fake.requests if r.method == "POST" and r.url.path in paths]


def picture(name: str = "logo.png", **more) -> dict:
    return given(PNG, name, mime_type="image/png", inline=True, **more)


def shown_inside(message) -> dict:
    """Each picture the HTML version carries beside it: its Content-ID, name, disposition
    and bytes."""
    related = next(p for p in message.walk() if p.get_content_type() == "multipart/related")
    return {
        p["Content-ID"]: (p.get_filename(), p.get_content_disposition(), p.get_payload(decode=True))
        for p in related.iter_parts()
        if p.get_content_maintype() == "image"
    }


def test_a_sent_picture_is_shown_inside_the_text_and_is_not_a_file(make_session):
    message, result, _ = send(make_session, [picture()], html_body=SHOWN)

    assert shown_inside(message) == {"<att0>": ("logo.png", "inline", PNG)}
    assert files_of(message) == []
    assert result["inline_pictures"] == ["logo.png"]
    assert "attachments" not in result
    assert 'src="cid:att0"' in message.get_body(("html",)).get_content()


@pytest.mark.parametrize("send_too", [False, True])
def test_a_draft_carries_a_picture_inside_its_text(make_session, send_too):
    session, fake = make_session({**ROUTES, **MAILBOX})

    result = call(
        server.build_server(session, send=send_too),
        "create_draft",
        {"to": "a@example.org", "body": "Here", "html_body": SHOWN, "attachments": [picture()]},
    )

    assert shown_inside(drafted(fake)) == {"<att0>": ("logo.png", "inline", PNG)}
    assert result["inline_pictures"] == ["logo.png"]
    assert "attachments" not in result


def test_a_pictures_number_counts_every_attachment_before_it(make_session):
    markup = '<img src="cid:att1"><img src="cid:att2">'
    attachments = [given(NOTES), picture("a.png"), picture("b.png")]

    message, result, _ = send(make_session, attachments, html_body=markup)

    assert list(shown_inside(message)) == ["<att1>", "<att2>"]
    assert [name for name, _, _ in files_of(message)] == ["notes.csv"]
    assert result["attachments"] == ["notes.csv"]
    assert result["inline_pictures"] == ["a.png", "b.png"]


def test_a_picture_from_this_mailbox_takes_its_type_from_there(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX, **PICTURES})

    call(
        server.build_server(session, send=True),
        "send_message",
        {
            "to": "a@example.org",
            "subject": "Hi",
            "body": "Here",
            "html_body": SHOWN,
            "attachments": [{"message_id": "m6", "part_id": "2", "inline": True}],
        },
    )

    assert shown_inside(sent_message(fake)[0]) == {"<att0>": ("chart.png", "inline", PNG)}


@pytest.mark.parametrize(
    ("attachments", "html_body", "why"),
    [
        ([picture()], None, "needs html_body"),
        ([given(PNG, "logo.png", inline=True)], SHOWN, "isn't a picture"),
        ([given(PDF, "menu.pdf", mime_type="application/pdf", inline=True)], SHOWN, "a picture"),
        ([picture()], "<p>no picture here</p>", "doesn't show attachment 0"),
        ([picture()], "<p>cid:att0</p>", "doesn't show attachment 0"),
        ([given(NOTES), picture()], SHOWN, "doesn't show attachment 1"),
        ([given(NOTES), picture()], '<img src="cid:att10">', "doesn't show attachment 1"),
    ],
)
def test_a_picture_that_would_not_be_seen_is_refused_and_nothing_is_sent(
    make_session, attachments, html_body, why
):
    session, fake = make_session({**ROUTES, **MAILBOX})
    arguments = {"to": "a@example.org", "subject": "Hi", "body": "x", "attachments": attachments}

    with pytest.raises(ToolError, match=why):
        call(
            server.build_server(session, send=True),
            "send_message",
            arguments | ({"html_body": html_body} if html_body else {}),
        )

    assert sends(fake) == []


def test_a_picture_html_body_does_not_show_is_refused_before_any_file_is_fetched(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX, **PICTURES})
    attachments = [{"message_id": "m6", "part_id": "2", "inline": True}]

    with pytest.raises(gmail.GmailError, match="doesn't show attachment 0"):
        gmail.send_message(
            session, ["a@example.org"], "Hi", "x", html_body="<p>x</p>", attachments=attachments
        )

    assert not [r for r in fake.requests if "/messages/m6" in r.url.path]


def test_a_picture_is_refused_on_a_draft_too(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX})

    with pytest.raises(ToolError, match="needs html_body"):
        call(
            server.build_server(session),
            "create_draft",
            {"to": "a@example.org", "body": "x", "attachments": [picture()]},
        )

    assert wrote(fake) == []


def test_pictures_count_towards_the_limit_together_with_files(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX})
    half = b"x" * (gmail.MAX_FORWARD_BYTES // 2 + 1)
    attachments = [given(half), given(half, "big.png", mime_type="image/png", inline=True)]

    with pytest.raises(gmail.GmailError, match="over 10 MB together"):
        gmail.send_message(
            session,
            ["a@example.org"],
            "Hi",
            "x",
            html_body='<img src="cid:att1">',
            attachments=attachments,
        )

    assert sends(fake) == []


def test_inline_must_be_true_or_false(make_session):
    session, fake = make_session({**ROUTES, **MAILBOX})

    with pytest.raises(gmail.GmailError, match="true or false"):
        gmail.send_message(
            session,
            ["a@example.org"],
            "Hi",
            "x",
            html_body=SHOWN,
            attachments=[given(PNG, "a.png", mime_type="image/png", inline="yes")],
        )

    assert sends(fake) == []


def test_the_inline_field_is_described_and_left_out_when_false(make_session):
    session, _ = make_session({})
    tools = {t.name: t for t in anyio.run(server.build_server(session, send=True).list_tools)}

    for name in ("create_draft", "send_message", "reply"):
        fields = tools[name].input_schema["$defs"]["NewAttachment"]["properties"]
        assert fields["inline"]["type"] == "boolean"
        assert "cid:attN" in fields["inline"]["description"]
        assert "cid:attN" in tools[name].description
    plain = server.NewAttachment(filename="a", content="aGk=")
    assert server._specs([plain]) == [{"filename": "a", "content": "aGk="}]


def quoting(tool: str, **arguments) -> dict:
    """The arguments of a quoting reply to m1, by `reply` or by a draft."""
    if tool == "reply":
        return {"message_id": "m1", **arguments}
    return {"to": "a@example.org", "reply_to_message_id": "m1", **arguments}


def written(fake):
    """The message the last draft or send carried."""
    return (
        drafted(fake) if fake.requests[-1].url.path.endswith("/drafts") else sent_message(fake)[0]
    )


@pytest.mark.parametrize("tool", ["reply", "create_draft"])
def test_a_quoting_reply_carries_the_originals_pictures_and_its_own(make_session, tool):
    raw = formatted('<img src="cid:pic1">', {"cid": "<pic1>", "filename": "old.png"})
    session, fake = forwarding(make_session, raw)
    fake.routes.update(MAILBOX)

    result = call(
        server.build_server(session, send=True),
        tool,
        quoting(tool, body="Yes", html_body=SHOWN, attachments=[picture()]),
    )

    assert list(shown_inside(written(fake))) == ["<pic1>", "<att0>"]
    assert result["inline_pictures"] == ["old.png", "logo.png"]


@pytest.mark.parametrize("tool", ["reply", "create_draft"])
def test_pictures_share_the_limit_with_the_quoted_original(make_session, tool):
    raw = formatted("<p>" + "y" * 7_000_000 + "</p>")
    session, fake = forwarding(make_session, raw)
    fake.routes.update(MAILBOX)
    big = given(b"z" * 3_500_000, "big.png", mime_type="image/png", inline=True)

    with pytest.raises(ToolError, match="together"):
        call(
            server.build_server(session, send=True),
            tool,
            quoting(tool, body="Yes", html_body=SHOWN, attachments=[big]),
        )

    assert wrote(fake) == []


def test_a_reply_without_the_quote_lists_only_its_own_pictures(make_session):
    raw = formatted('<img src="cid:pic1">', {"cid": "<pic1>", "filename": "old.png"})
    session, fake = forwarding(make_session, raw)

    result = call(
        server.build_server(session, send=True),
        "reply",
        {
            "message_id": "m1",
            "body": "Yes",
            "html_body": SHOWN,
            "quote_original": False,
            "attachments": [picture()],
        },
    )

    assert list(shown_inside(sent_message(fake)[0])) == ["<att0>"]
    assert result["inline_pictures"] == ["logo.png"]


@pytest.mark.parametrize("tool", ["reply", "create_draft"])
def test_a_picture_named_like_one_in_the_quoted_original_is_refused(make_session, tool):
    raw = formatted('<img src="cid:ATT0">', {"cid": "<ATT0>", "filename": "old.png"})
    session, fake = forwarding(make_session, raw)
    fake.routes.update(MAILBOX)
    arguments = quoting(tool, body="Yes", html_body=SHOWN, attachments=[picture()])

    with pytest.raises(ToolError, match="already has a picture called att0"):
        call(server.build_server(session, send=True), tool, arguments)

    assert wrote(fake) == []
