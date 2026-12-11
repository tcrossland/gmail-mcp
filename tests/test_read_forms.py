"""Reading a message or a thread as headers only, or a message with its HTML."""

import json

import anyio
import pytest
from conftest import API_PATH, b64
from mcp.server.mcpserver.exceptions import ToolError

from gmail_mcp import gmail, mime, server

MARKUP = '<p>See the <b>menu</b> at <a href="https://example.org/m">this link</a>.</p>'


HEADERS = [
    {"name": "From", "value": "Ann <ann@example.org>"},
    {"name": "Subject", "value": "Lunch"},
]
FORMATTED = {
    "id": "m1",
    "threadId": "t1",
    "snippet": "See the menu",
    "payload": {
        "mimeType": "multipart/mixed",
        "headers": HEADERS,
        "parts": [
            {"mimeType": "text/plain", "body": {"data": b64("See the menu.")}},
            {"mimeType": "text/html", "body": {"data": b64(MARKUP)}},
            {
                "partId": "2",
                "mimeType": "application/pdf",
                "filename": "menu.pdf",
                "body": {"attachmentId": "a1", "size": 9},
            },
        ],
    },
}
PLAIN = {
    "id": "m2",
    "threadId": "t1",
    "payload": {"mimeType": "text/plain", "headers": HEADERS, "body": {"data": b64("Just text.")}},
}
# What Gmail sends for the summary's field mask: headers, and each part's id and name.
BARE = {
    "id": "m1",
    "threadId": "t1",
    "snippet": "See the menu",
    "payload": {"headers": HEADERS, "parts": [{}, {}, {"partId": "2", "filename": "menu.pdf"}]},
}


def message_route(request):
    return BARE if "fields" in request.url.params else FORMATTED


def thread_route(request):
    one = BARE if "fields" in request.url.params else FORMATTED
    return {"id": "t1", "messages": [one, {**one, "id": "m3"}]}


ROUTES = {
    ("GET", f"{API_PATH}/messages/m1"): message_route,
    ("GET", f"{API_PATH}/messages/m2"): PLAIN,
    ("GET", f"{API_PATH}/threads/t1"): thread_route,
}


def call(session, name, arguments):
    result = anyio.run(server.build_server(session).call_tool, name, arguments)
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def asked_for(fake) -> list[str]:
    return [r.url.params.get("format") for r in fake.requests if r.method == "GET"]


def fields_asked(fake) -> str:
    """The field mask of the last read, which must name no body."""
    fields = fake.requests[-1].url.params["fields"]
    assert "body" not in fields and "data" not in fields
    return fields


def test_a_message_read_as_headers_has_no_body_and_asks_gmail_for_none(make_session):
    session, fake = make_session(ROUTES)

    result = call(session, "get_message", {"message_id": "m1", "format": "headers"})

    assert result["subject"] == "Lunch" and result["from"] == "Ann <ann@example.org>"
    assert result["snippet"] == "See the menu"
    assert "body" not in result
    assert result["mailbox"] == "work"
    assert result["attachments"] == ["menu.pdf"]
    assert fields_asked(fake).startswith("id,threadId,labelIds,snippet,payload(headers,")


def test_a_thread_read_as_headers_lists_each_message_without_a_body(make_session):
    session, fake = make_session(ROUTES)

    result = call(session, "get_thread", {"thread_id": "t1", "format": "headers"})

    assert [m["message_id"] for m in result["messages"]] == ["m1", "m3"]
    assert all("body" not in m and m["subject"] == "Lunch" for m in result["messages"])
    assert all(m["attachments"] == ["menu.pdf"] for m in result["messages"])
    assert fields_asked(fake).startswith("id,messages(id,threadId,")


def test_a_file_nested_inside_other_parts_is_named_in_a_summary():
    nested = {"partId": "0.1.2", "filename": "deep.pdf"}
    for _ in range(gmail.PARTS_DEPTH - 1):
        nested = {"parts": [{"filename": ""}, nested]}

    listed = gmail.message_listed({"id": "m1", "payload": {"parts": [nested]}})

    assert listed["attachments"] == ["deep.pdf"]
    assert gmail.MESSAGE_SUMMARY["fields"].count("parts(") == gmail.PARTS_DEPTH


def test_a_message_with_no_files_says_so_in_a_summary():
    assert gmail.message_listed({"id": "m1", "payload": {"headers": HEADERS}})["attachments"] == []


def test_a_message_read_as_html_gives_its_markup_and_its_attachments(make_session):
    session, fake = make_session(ROUTES)

    result = call(session, "get_message", {"message_id": "m1", "format": "html"})

    assert result["body"]["html"] == MARKUP
    assert result["body"]["truncated"] is False
    assert "text" not in result["body"]
    assert [a["filename"] for a in result["body"]["attachments"]] == ["menu.pdf"]
    assert asked_for(fake) == ["full"]


def test_a_message_with_no_html_read_as_html_gives_its_text_and_says_so(make_session):
    session, _ = make_session(ROUTES)

    result = call(session, "get_message", {"message_id": "m2", "format": "html"})

    assert result["body"]["html"] == ""
    assert result["body"]["text"] == "Just text."


def test_long_html_is_cut_and_marked():
    payload = {"mimeType": "text/html", "body": {"data": b64("<p>" + "a" * 50)}}

    body = mime.body_html(payload, limit=10)

    assert body["html"] == "<p>aaaaaaa"
    assert body["truncated"] is True


def test_html_named_as_a_file_is_an_attachment_not_the_body():
    payload = {
        "mimeType": "multipart/mixed",
        "parts": [
            {"mimeType": "text/plain", "body": {"data": b64("Report attached.")}},
            {"mimeType": "text/html", "filename": "r.html", "body": {"data": b64("<p>x</p>")}},
        ],
    }

    body = mime.body_html(payload)

    assert body["html"] == "" and body["text"] == "Report attached."


def test_reading_as_text_is_unchanged_and_is_the_default(make_session):
    session, fake = make_session(ROUTES)

    default = call(session, "get_message", {"message_id": "m1"})
    named = call(session, "get_message", {"message_id": "m1", "format": "text"})

    assert default == named
    assert default["body"]["text"] == "See the menu."
    assert "html" not in default["body"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_message", {"message_id": "m1", "format": "raw"}),
        ("get_thread", {"thread_id": "t1", "format": "html"}),
    ],
)
def test_a_form_a_tool_does_not_have_is_refused_before_any_request(make_session, tool, arguments):
    session, fake = make_session(ROUTES)

    with pytest.raises(ToolError):
        call(session, tool, arguments)

    assert asked_for(fake) == []


@pytest.mark.parametrize(("read", "item"), [(gmail.get_message, "m1"), (gmail.get_thread, "t1")])
def test_a_form_is_checked_below_the_tool_as_well(make_session, read, item):
    session, fake = make_session(ROUTES)

    with pytest.raises(gmail.GmailError, match="format"):
        read(session, item, "minimal")

    assert asked_for(fake) == []


def test_html_parts_that_hold_nothing_leave_the_text(make_session):
    empty = {"mimeType": "text/html", "body": {}}
    payload = {
        "mimeType": "multipart/mixed",
        "parts": [{"mimeType": "text/plain", "body": {"data": b64("Words.")}}, empty, empty],
    }

    body = mime.body_html(payload)

    assert body["html"] == "" and body["text"] == "Words."


def test_the_tool_cuts_html_where_its_description_says(make_session):
    long = {"mimeType": "text/html", "body": {"data": b64("a" * 100_001)}}
    session, _ = make_session({("GET", f"{API_PATH}/messages/m1"): {"id": "m1", "payload": long}})

    body = call(session, "get_message", {"message_id": "m1", "format": "html"})["body"]

    assert len(body["html"]) == 100_000 and body["truncated"] is True
