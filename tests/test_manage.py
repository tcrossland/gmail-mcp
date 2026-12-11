"""The tools a mailbox gets only when it was signed in with --manage."""

import base64
import email
import json

import anyio
import httpx2
import pytest
from conftest import API_PATH
from mcp.server.mcpserver.exceptions import ToolError

from gmail_mcp import server

MESSAGE = {"id": "m1", "threadId": "t1", "labelIds": ["INBOX"]}
THREAD = {"id": "t1", "messages": [MESSAGE]}
USER_LABEL = {"id": "Label_7", "name": "Receipts", "type": "user"}
DRAFT_HEADERS = [
    {"name": "Subject", "value": "Re: Lunch"},
    {"name": "In-Reply-To", "value": "<orig@example.org>"},
    {"name": "References", "value": "<first@example.org> <orig@example.org>"},
]
DRAFT = {
    "id": "d1",
    "message": {"id": "m9", "threadId": "t1", "payload": {"headers": DRAFT_HEADERS}},
}
EMPTY = httpx2.Response(204)

ROUTES = {
    ("POST", f"{API_PATH}/threads/t1/modify"): THREAD,
    ("POST", f"{API_PATH}/messages/m1/modify"): MESSAGE,
    ("POST", f"{API_PATH}/threads/t1/trash"): THREAD,
    ("POST", f"{API_PATH}/threads/t1/untrash"): THREAD,
    ("POST", f"{API_PATH}/messages/m1/trash"): MESSAGE,
    ("POST", f"{API_PATH}/messages/m1/untrash"): MESSAGE,
    ("POST", f"{API_PATH}/labels"): USER_LABEL,
    ("GET", f"{API_PATH}/labels/Label_7"): USER_LABEL,
    ("GET", f"{API_PATH}/labels/INBOX"): {"id": "INBOX", "name": "INBOX", "type": "system"},
    ("PATCH", f"{API_PATH}/labels/Label_7"): {**USER_LABEL, "name": "Bills"},
    ("DELETE", f"{API_PATH}/labels/Label_7"): EMPTY,
    ("GET", f"{API_PATH}/drafts/d1"): DRAFT,
    ("PUT", f"{API_PATH}/drafts/d1"): DRAFT,
    ("DELETE", f"{API_PATH}/drafts/d1"): EMPTY,
}

# Each manage tool: its arguments, then the one request that changes something.
CALLS = {
    "label_thread": ({"thread_id": "t1", "label_ids": ["Label_7"]}, "POST threads/t1/modify"),
    "unlabel_thread": ({"thread_id": "t1", "label_ids": "INBOX"}, "POST threads/t1/modify"),
    "label_message": ({"message_id": "m1", "label_ids": ["STARRED"]}, "POST messages/m1/modify"),
    "unlabel_message": ({"message_id": "m1", "label_ids": ["UNREAD"]}, "POST messages/m1/modify"),
    "update_message_labels": (
        {"message_id": "m1", "add_label_ids": ["Label_7"], "remove_label_ids": "INBOX"},
        "POST messages/m1/modify",
    ),
    "trash_thread": ({"thread_id": "t1"}, "POST threads/t1/trash"),
    "untrash_thread": ({"thread_id": "t1"}, "POST threads/t1/untrash"),
    "trash_message": ({"message_id": "m1"}, "POST messages/m1/trash"),
    "untrash_message": ({"message_id": "m1"}, "POST messages/m1/untrash"),
    "mark_thread_spam": ({"thread_id": "t1"}, "POST threads/t1/modify"),
    "unmark_thread_spam": ({"thread_id": "t1"}, "POST threads/t1/modify"),
    "mark_message_spam": ({"message_id": "m1"}, "POST messages/m1/modify"),
    "unmark_message_spam": ({"message_id": "m1"}, "POST messages/m1/modify"),
    "create_label": ({"name": "Receipts"}, "POST labels"),
    "update_label": ({"label_id": "Label_7", "name": "Bills"}, "PATCH labels/Label_7"),
    "delete_label": ({"label_id": "Label_7"}, "DELETE labels/Label_7"),
    "update_draft": ({"draft_id": "d1", "to": "a@example.org", "body": "new"}, "PUT drafts/d1"),
    "delete_draft": ({"draft_id": "d1"}, "DELETE drafts/d1"),
}


def call(mcp_server, name, arguments):
    result = anyio.run(mcp_server.call_tool, name, arguments)
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def tool_names(mcp_server):
    return sorted(t.name for t in anyio.run(mcp_server.list_tools))


def test_a_managing_server_registers_the_eight_tools_and_exactly_these(make_session):
    session, _ = make_session({})

    assert sorted(CALLS) == sorted(server.MANAGE_TOOL_NAMES)
    assert tool_names(server.build_server(session, manage=True)) == sorted(
        server.TOOL_NAMES + server.MANAGE_TOOL_NAMES
    )
    assert tool_names(server.build_server(session)) == sorted(server.TOOL_NAMES)


def test_no_tool_in_either_mode_can_send(make_session):
    session, _ = make_session({})
    names = tool_names(server.build_server(session, manage=True))
    assert not [n for n in names if any(w in n for w in ("send", "forward", "reply"))]


@pytest.mark.parametrize("tool", sorted(CALLS))
def test_each_tool_makes_its_call_and_names_the_mailbox(make_session, tool):
    arguments, expected = CALLS[tool]
    session, fake = make_session(ROUTES, alias="work", address="me@example.com")

    result = call(server.build_server(session, manage=True), tool, arguments)

    assert (result["mailbox"], result["address"]) == ("work", "me@example.com")
    method, path = expected.split()
    changes = [p for p in fake.paths() if not p.startswith("GET ") and p != "POST /token"]
    assert changes == [f"{method} {API_PATH}/{path}"]


def test_no_manage_tool_sends_or_deletes_a_message_or_thread(make_session):
    session, fake = make_session(ROUTES)
    mcp_server = server.build_server(session, manage=True)
    for tool, (arguments, _) in CALLS.items():
        call(mcp_server, tool, arguments)

    for path in fake.paths():
        assert "send" not in path
        assert not (path.startswith("DELETE") and ("/messages" in path or "/threads" in path))


@pytest.mark.parametrize("tool", sorted(CALLS))
def test_a_failure_names_the_mailbox(make_session, tool):
    session, _ = make_session({}, alias="work")
    with pytest.raises(ToolError, match=r"\[work\]"):
        anyio.run(server.build_server(session, manage=True).call_tool, tool, CALLS[tool][0])


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("label_thread", {"thread_id": "t1/../x", "label_ids": ["Label_7"]}),
        ("label_message", {"message_id": "m1", "label_ids": ["a/b"]}),
        ("trash_thread", {"thread_id": "../t1"}),
        ("untrash_message", {"message_id": "m1?x=1"}),
        ("mark_message_spam", {"message_id": ""}),
        ("update_label", {"label_id": "Label_7/x", "name": "n"}),
        ("delete_label", {"label_id": "a b"}),
        ("update_draft", {"draft_id": "d1/send", "to": "a@example.org", "body": "x"}),
        ("delete_draft", {"draft_id": "../d1"}),
    ],
)
def test_a_bad_id_is_refused_before_any_request(make_session, tool, arguments):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match="not a Gmail id"):
        anyio.run(server.build_server(session, manage=True).call_tool, tool, arguments)
    assert fake.requests == []


def test_labelling_adds_and_unlabelling_removes(make_session):
    session, fake = make_session(ROUTES)
    mcp_server = server.build_server(session, manage=True)

    result = call(
        mcp_server, "label_thread", {"thread_id": "t1", "label_ids": ["Label_7", "STARRED"]}
    )
    call(mcp_server, "unlabel_message", {"message_id": "m1", "label_ids": "INBOX"})

    assert fake.json_body(1) == {"addLabelIds": ["Label_7", "STARRED"], "removeLabelIds": []}
    assert fake.json_body(2) == {"addLabelIds": [], "removeLabelIds": ["INBOX"]}
    assert result["thread_id"] == "t1"
    assert result["messages"] == [{"message_id": "m1", "labels": ["INBOX"]}]


@pytest.mark.parametrize(
    "tool", ["label_thread", "unlabel_thread", "label_message", "unlabel_message"]
)
@pytest.mark.parametrize("label_ids", [["TRASH"], ["Label_7", "SPAM"], []])
def test_label_tools_leave_trash_and_spam_to_their_own_tools(make_session, tool, label_ids):
    session, fake = make_session(ROUTES)
    key = "thread_id" if "thread" in tool else "message_id"
    with pytest.raises(ToolError):
        anyio.run(
            server.build_server(session, manage=True).call_tool,
            tool,
            {key: "t1" if "thread" in tool else "m1", "label_ids": label_ids},
        )
    assert fake.requests == []


def test_more_than_a_hundred_labels_are_refused(make_session):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match="100"):
        anyio.run(
            server.build_server(session, manage=True).call_tool,
            "label_thread",
            {"thread_id": "t1", "label_ids": [f"Label_{n}" for n in range(101)]},
        )
    assert fake.requests == []


def test_spam_moves_out_of_the_inbox_and_not_spam_moves_back(make_session):
    session, fake = make_session(ROUTES)
    mcp_server = server.build_server(session, manage=True)

    call(mcp_server, "mark_thread_spam", {"thread_id": "t1"})
    call(mcp_server, "unmark_message_spam", {"message_id": "m1"})

    assert fake.json_body(1) == {"addLabelIds": ["SPAM"], "removeLabelIds": ["INBOX"]}
    assert fake.json_body(2) == {"addLabelIds": ["INBOX"], "removeLabelIds": ["SPAM"]}


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("update_label", {"label_id": "INBOX", "name": "Mine"}),
        ("delete_label", {"label_id": "INBOX"}),
    ],
)
def test_a_system_label_is_never_renamed_or_deleted(make_session, tool, arguments):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match="system label"):
        anyio.run(server.build_server(session, manage=True).call_tool, tool, arguments)
    assert [p for p in fake.paths() if not p.startswith("GET ")] == ["POST /token"]


@pytest.mark.parametrize("name", ["", "   ", "x" * 226, "two\nlines"])
def test_a_label_needs_a_usable_name(make_session, name):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match="label name"):
        anyio.run(
            server.build_server(session, manage=True).call_tool, "create_label", {"name": name}
        )
    assert fake.requests == []


def test_deleting_says_what_went_and_that_it_is_permanent(make_session):
    session, _ = make_session(ROUTES)
    mcp_server = server.build_server(session, manage=True)

    label = call(mcp_server, "delete_label", {"label_id": "Label_7"})
    draft = call(mcp_server, "delete_draft", {"draft_id": "d1"})

    assert label["deleted_label"] == {"id": "Label_7", "name": "Receipts"}
    assert draft["deleted_draft_id"] == "d1"


def test_updating_a_draft_keeps_its_thread_and_reply_headers(make_session):
    session, fake = make_session(ROUTES, address="me@example.com")

    result = call(
        server.build_server(session, manage=True),
        "update_draft",
        {
            "draft_id": "d1",
            "to": ["a@example.org"],
            "body": "See you at one.",
            "cc": "b@example.org",
        },
    )

    sent = fake.json_body(len(fake.requests) - 1)["message"]
    assert sent["threadId"] == "t1"
    raw = sent["raw"]
    message = email.message_from_bytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    assert message["From"] is None, "Gmail writes From itself"
    assert message["To"] == "a@example.org"
    assert message["Cc"] == "b@example.org"
    assert message["Subject"] == "Re: Lunch"
    assert message["In-Reply-To"] == "<orig@example.org>"
    assert message["References"] == "<first@example.org> <orig@example.org>"
    assert "See you at one." in message.get_payload(0).get_payload(decode=True).decode()
    assert result["draft_id"] == "d1"
    assert result["subject"] == "Re: Lunch"


def test_updating_a_draft_with_a_subject_replaces_it(make_session):
    session, fake = make_session(ROUTES)
    result = call(
        server.build_server(session, manage=True),
        "update_draft",
        {"draft_id": "d1", "to": "a@example.org", "body": "x", "subject": "Dinner instead"},
    )
    assert result["subject"] == "Dinner instead"


def test_tools_that_lose_or_overwrite_something_are_marked_destructive(make_session):
    session, _ = make_session({})
    tools = anyio.run(server.build_server(session, manage=True).list_tools)
    destructive = {t.name for t in tools if t.annotations.destructive_hint}

    assert destructive == {
        "unlabel_thread",
        "unlabel_message",
        "update_message_labels",
        "trash_thread",
        "trash_message",
        "mark_thread_spam",
        "mark_message_spam",
        "update_label",
        "delete_label",
        "update_draft",
        "delete_draft",
    }
    assert not [
        t.name for t in tools if t.name in server.MANAGE_TOOL_NAMES and t.annotations.read_only_hint
    ]


def test_an_empty_answer_to_anything_but_a_delete_is_still_an_error(make_session):
    session, _ = make_session(
        {
            ("GET", f"{API_PATH}/threads/t1"): httpx2.Response(204),
            ("POST", f"{API_PATH}/threads/t1/trash"): httpx2.Response(200),
        }
    )
    mcp_server = server.build_server(session, manage=True)
    for tool in ("get_thread", "trash_thread"):
        with pytest.raises(ToolError, match="isn't JSON"):
            anyio.run(mcp_server.call_tool, tool, {"thread_id": "t1"})


@pytest.mark.parametrize("label_ids", [["trash"], ["Spam"]])
def test_trash_and_spam_are_refused_as_labels_in_any_case(make_session, label_ids):
    session, fake = make_session(ROUTES)
    with pytest.raises(ToolError, match="trash or spam tools"):
        anyio.run(
            server.build_server(session, manage=True).call_tool,
            "label_message",
            {"message_id": "m1", "label_ids": label_ids},
        )
    assert fake.requests == []


def draft_with(headers=(), parts=()):
    payload = {"headers": [*DRAFT_HEADERS, *headers], "parts": list(parts)}
    return {"id": "d1", "message": {"id": "m9", "threadId": "t1", "payload": payload}}


@pytest.mark.parametrize(
    ("draft", "reason"),
    [
        (
            draft_with(parts=[{"filename": "bill.pdf", "mimeType": "application/pdf", "body": {}}]),
            "attachment",
        ),
        (draft_with(headers=[{"name": "From", "value": "Me <other@example.com>"}]), "From"),
        (
            draft_with(headers=[{"name": "From", "value": "me@example.com, b@example.com"}]),
            "From",
        ),
        (draft_with(headers=[{"name": "From", "value": "not an address"}]), "From"),
        (draft_with(headers=[{"name": "Reply-To", "value": "desk@example.com"}]), "Reply-To"),
        (
            draft_with(
                parts=[{"filename": "", "mimeType": "image/png", "body": {"attachmentId": "a1"}}]
            ),
            "attachment",
        ),
        (draft_with(parts=[{"mimeType": "text/calendar", "body": {"data": ""}}]), "attachment"),
        (
            draft_with(
                parts=[
                    {
                        "mimeType": "multipart/related",
                        "parts": [
                            {"mimeType": "text/html", "body": {"data": ""}},
                            {"mimeType": "image/gif", "body": {"attachmentId": "a2"}},
                        ],
                    }
                ]
            ),
            "attachment",
        ),
    ],
)
def test_a_draft_that_an_update_would_damage_is_left_alone(make_session, draft, reason):
    session, fake = make_session({**ROUTES, ("GET", f"{API_PATH}/drafts/d1"): draft})
    with pytest.raises(ToolError, match=reason):
        anyio.run(
            server.build_server(session, manage=True).call_tool,
            "update_draft",
            {"draft_id": "d1", "to": "a@example.org", "body": "x"},
        )
    assert not [p for p in fake.paths() if p.startswith("PUT")]


def test_a_draft_from_this_mailbox_under_a_display_name_can_be_updated(make_session):
    text = {
        "mimeType": "multipart/alternative",
        "parts": [
            {"mimeType": "text/plain", "body": {"data": ""}},
            {"mimeType": "text/html", "body": {"data": ""}},
        ],
    }
    own = draft_with(headers=[{"name": "From", "value": "Me <ME@example.com>"}], parts=[text])
    session, _ = make_session({**ROUTES, ("GET", f"{API_PATH}/drafts/d1"): own})
    result = call(
        server.build_server(session, manage=True),
        "update_draft",
        {"draft_id": "d1", "to": "a@example.org", "body": "x"},
    )
    assert result["draft_id"] == "d1"


def test_updating_a_draft_that_is_not_a_reply_adds_no_reply_headers(make_session):
    alone = {"id": "d1", "message": {"id": "m9", "payload": {"headers": []}}}
    session, fake = make_session(
        {
            ("GET", f"{API_PATH}/drafts/d1"): alone,
            ("PUT", f"{API_PATH}/drafts/d1"): alone,
        }
    )
    call(
        server.build_server(session, manage=True),
        "update_draft",
        {"draft_id": "d1", "to": "a@example.org", "body": "x", "subject": "Hello"},
    )
    sent = fake.json_body(len(fake.requests) - 1)["message"]
    assert "threadId" not in sent
    raw = sent["raw"]
    message = email.message_from_bytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    assert message["In-Reply-To"] is None
    assert message["References"] is None
    assert message["Subject"] == "Hello"


def sent_body(fake):
    (request,) = [r for r in fake.requests if r.url.path.endswith("/modify")]
    return json.loads(request.content)


@pytest.mark.parametrize(
    ("arguments", "body"),
    [
        (
            {"add_label_ids": ["Label_7", "STARRED"], "remove_label_ids": "INBOX"},
            {"addLabelIds": ["Label_7", "STARRED"], "removeLabelIds": ["INBOX"]},
        ),
        ({"add_label_ids": "Label_7"}, {"addLabelIds": ["Label_7"], "removeLabelIds": []}),
        ({"remove_label_ids": ["UNREAD"]}, {"addLabelIds": [], "removeLabelIds": ["UNREAD"]}),
    ],
)
def test_labels_are_added_and_removed_in_one_call(make_session, arguments, body):
    session, fake = make_session(ROUTES)
    result = call(
        server.build_server(session, manage=True),
        "update_message_labels",
        {"message_id": "m1", **arguments},
    )
    assert sent_body(fake) == body
    assert (result["message_id"], result["labels"]) == ("m1", ["INBOX"])


@pytest.mark.parametrize(
    ("arguments", "says"),
    [
        ({}, "at least one label id"),
        ({"add_label_ids": [], "remove_label_ids": []}, "at least one label id"),
        ({"add_label_ids": ["Label_7"], "remove_label_ids": ["Label_7"]}, "both"),
        ({"add_label_ids": ["TRASH"]}, "trash or spam tools"),
        ({"remove_label_ids": ["spam"]}, "trash or spam tools"),
        ({"add_label_ids": ["a/b"]}, "id"),
        ({"add_label_ids": [f"L{i}" for i in range(101)]}, "at most 100"),
    ],
)
def test_a_label_change_that_cannot_be_made_is_refused_before_any_request(
    make_session, arguments, says
):
    session, fake = make_session(ROUTES, alias="work")
    with pytest.raises(ToolError, match=says):
        call(
            server.build_server(session, manage=True),
            "update_message_labels",
            {"message_id": "m1", **arguments},
        )
    assert not [p for p in fake.paths() if "modify" in p]
