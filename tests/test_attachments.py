"""Downloading an attachment: a read every mailbox has."""

import base64
import json

import anyio
import pytest
from conftest import API_PATH
from mcp.server.mcpserver.exceptions import ToolError

from gmail_mcp import gmail, server

PDF = b"%PDF-1.7\n\x00\x01\x02 not really a pdf \xff\xfe"
PNG = b"\x89PNG\r\n\x1a\n not really a png"
LONG_ID = "A" * 400 + "-_9"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def attached(part_id, filename, mime_type, size, charset=None, **body):
    content_type = f"{mime_type}; charset={charset}" if charset else mime_type
    return {
        "partId": part_id,
        "filename": filename,
        "mimeType": mime_type,
        "headers": [{"name": "Content-Type", "value": content_type}],
        "body": {"size": size, **body},
    }


MESSAGE = {
    "id": "m1",
    "threadId": "t1",
    "payload": {
        "mimeType": "multipart/mixed",
        "parts": [
            {"partId": "0", "filename": "", "mimeType": "text/plain", "body": {"size": 2}},
            attached("1", "menu.pdf", "application/pdf", len(PDF), attachmentId=LONG_ID),
            attached("2", "notes.txt", "text/plain", 9, "utf-8", data=b64("café\nok\n".encode())),
            attached("3", "photo.png", "image/png", len(PNG), attachmentId="img"),
            attached(
                "4",
                "huge.zip",
                "application/zip",
                gmail.MAX_ATTACHMENT_BYTES + 1,
                attachmentId="big",
            ),
            attached("5", "lying.bin", "application/octet-stream", 10, attachmentId="liar"),
            attached("6", "latin.csv", "text/csv", 5, "iso-8859-1", attachmentId="csv"),
        ],
    },
}
ROUTES = {
    ("GET", f"{API_PATH}/messages/m1"): MESSAGE,
    ("GET", f"{API_PATH}/messages/m1/attachments/{LONG_ID}"): {"size": len(PDF), "data": b64(PDF)},
    ("GET", f"{API_PATH}/messages/m1/attachments/img"): {"size": len(PNG), "data": b64(PNG)},
    ("GET", f"{API_PATH}/messages/m1/attachments/liar"): {
        "size": 10,
        "data": b64(b"x" * (gmail.MAX_ATTACHMENT_BYTES + 1)),
    },
    ("GET", f"{API_PATH}/messages/m1/attachments/csv"): {
        "size": 5,
        "data": b64("é,b\n1\n".encode("latin-1")),
    },
}


def download(session, part_id, message_id="m1"):
    return anyio.run(
        server.build_server(session).call_tool,
        "download_attachment",
        {"message_id": message_id, "part_id": part_id},
    ).content


def test_reading_a_message_lists_what_is_needed_to_download_each_attachment(make_session):
    session, _ = make_session(ROUTES)
    result = anyio.run(server.build_server(session).call_tool, "get_message", {"message_id": "m1"})
    listed = json.loads(result.content[0].text)["body"]["attachments"]

    assert listed[0] == {
        "part_id": "1",
        "filename": "menu.pdf",
        "mime_type": "application/pdf",
        "size": len(PDF),
    }
    assert [a["part_id"] for a in listed] == ["1", "2", "3", "4", "5", "6"]


def test_a_binary_attachment_comes_back_whole_and_names_the_mailbox(make_session):
    session, fake = make_session(ROUTES, alias="work", address="me@example.com")

    about, file = download(session, "1")

    described = json.loads(about.text)
    assert (described["mailbox"], described["address"]) == ("work", "me@example.com")
    assert described["attachment"] == {
        "message_id": "m1",
        "part_id": "1",
        "filename": "menu.pdf",
        "mime_type": "application/pdf",
        "size": len(PDF),
    }
    assert file.type == "resource"
    assert file.resource.mime_type == "application/pdf"
    assert base64.b64decode(file.resource.blob) == PDF
    assert all(path.startswith(("GET ", "POST /token")) for path in fake.paths())


def test_an_image_comes_back_as_an_image(make_session):
    session, _ = make_session(ROUTES)

    _, file = download(session, "3")

    assert file.type == "image"
    assert file.mime_type == "image/png"
    assert base64.b64decode(file.data) == PNG


def test_a_text_attachment_comes_back_as_text(make_session):
    session, fake = make_session(ROUTES)

    (about,) = download(session, "2")

    described = json.loads(about.text)
    assert described["attachment"]["filename"] == "notes.txt"
    assert described["text"] == "café\nok\n"
    assert described["truncated"] is False
    assert not [p for p in fake.paths() if "/attachments/" in p]


def test_accents_in_the_answer_are_written_as_themselves_not_as_escapes(make_session):
    session, _ = make_session(ROUTES)
    (about,) = download(session, "2")
    assert "café" in about.text
    assert "\\u" not in about.text


def test_a_text_attachment_is_read_in_its_own_charset(make_session):
    session, _ = make_session(ROUTES)
    (about,) = download(session, "6")
    assert json.loads(about.text)["text"] == "é,b\n1\n"


def test_a_long_text_attachment_is_cut_and_says_so(make_session):
    long = ("line\n" * 100_000).encode()
    message = {
        **MESSAGE,
        "payload": {"parts": [attached("1", "log.txt", "text/plain", len(long), data=b64(long))]},
    }
    session, _ = make_session({("GET", f"{API_PATH}/messages/m1"): message})

    (about,) = download(session, "1")

    described = json.loads(about.text)
    assert len(described["text"]) == gmail.MAX_ATTACHMENT_CHARS
    assert described["truncated"] is True


def test_an_attachment_over_the_limit_is_refused_before_it_is_fetched(make_session):
    session, fake = make_session(ROUTES, alias="work")
    with pytest.raises(ToolError, match=r"\[work\] huge.zip is too large"):
        download(session, "4")
    assert not [p for p in fake.paths() if "/attachments/" in p]


def test_an_attachment_larger_than_gmail_said_is_still_refused(make_session):
    session, _ = make_session(ROUTES)
    with pytest.raises(ToolError, match="lying.bin is too large"):
        download(session, "5")


@pytest.mark.parametrize("part_id", ["0", "7", "1.2"])
def test_a_part_that_is_not_an_attachment_is_refused_and_the_real_ones_named(make_session, part_id):
    session, _ = make_session(ROUTES)
    with pytest.raises(ToolError, match=r"no attachment .* 1 \(menu.pdf\)"):
        download(session, part_id)


@pytest.mark.parametrize(
    ("message_id", "part_id"),
    [("../m1", "1"), ("m1", "1/../../x"), ("m1", ""), ("m1", "one"), ("m1", "1?alt=media")],
)
def test_a_bad_id_is_refused_before_any_request(make_session, message_id, part_id):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match="not a"):
        download(session, part_id, message_id)
    assert fake.requests == []


def test_an_attachment_id_that_could_change_the_request_is_refused(make_session):
    bad = attached("1", "x.pdf", "application/pdf", 3, attachmentId="a/../../drafts")
    message = {**MESSAGE, "payload": {"parts": [bad]}}
    session, fake = make_session({("GET", f"{API_PATH}/messages/m1"): message})
    with pytest.raises(ToolError, match="not a Gmail id"):
        download(session, "1")
    assert len([p for p in fake.paths() if p.startswith("GET")]) == 1


def test_a_file_of_twelve_megabytes_comes_back_whole(make_session):
    big = b"\x00" * 12_000_000
    part = {"partId": "1", "filename": "big.bin", "mimeType": "application/zip"}
    routes = {
        ("GET", f"{API_PATH}/messages/m1"): {
            "id": "m1",
            "payload": {"parts": [{**part, "body": {"attachmentId": "big", "size": len(big)}}]},
        },
        ("GET", f"{API_PATH}/messages/m1/attachments/big"): {"size": len(big), "data": b64(big)},
    }
    session, _ = make_session(routes)

    found = gmail.get_attachment(session, "m1", "1")

    assert found.data == big
    assert gmail.MAX_ATTACHMENT_BYTES == len(big)
