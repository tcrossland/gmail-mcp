"""Gmail filters: listed in every mailbox; made and deleted in one signed in with --filters."""

import json

import anyio
import httpx2
import pytest
from conftest import API_PATH
from mcp.server.mcpserver.exceptions import ToolError

from gmail_mcp import gmail, server

LABELS = {
    "labels": [
        {"id": "INBOX", "name": "INBOX"},
        {"id": "UNREAD", "name": "UNREAD"},
        {"id": "Label_7", "name": "Receipts"},
    ]
}
FILTERS = {
    "filter": [
        {
            "id": "f1",
            "criteria": {"from": "shop@example.org", "hasAttachment": True},
            "action": {"addLabelIds": ["Label_7"], "removeLabelIds": ["INBOX", "UNREAD"]},
        },
        {"id": "f2", "criteria": {"query": "list:news"}, "action": {"forward": "me@example.net"}},
    ]
}


def test_filters_are_listed_with_their_labels_named(make_session):
    session, _ = make_session(
        {
            ("GET", f"{API_PATH}/settings/filters"): FILTERS,
            ("GET", f"{API_PATH}/labels"): LABELS,
        }
    )

    assert gmail.list_filters(session) == [
        {
            "filter_id": "f1",
            "criteria": {"from": "shop@example.org", "hasAttachment": True},
            "add_labels": ["Receipts"],
            "remove_labels": ["INBOX", "UNREAD"],
        },
        {
            "filter_id": "f2",
            "criteria": {"query": "list:news"},
            "add_labels": [],
            "remove_labels": [],
            "forward_to": "me@example.net",
        },
    ]


def test_a_label_gmail_does_not_list_keeps_its_id(make_session):
    session, _ = make_session(
        {
            ("GET", f"{API_PATH}/settings/filters"): {
                "filter": [{"id": "f1", "action": {"addLabelIds": ["Label_9"]}}]
            },
            ("GET", f"{API_PATH}/labels"): LABELS,
        }
    )

    (listed,) = gmail.list_filters(session)

    assert listed["add_labels"] == ["Label_9"]
    assert listed["criteria"] == {}


@pytest.mark.parametrize("answer", [{}, httpx2.Response(200, content=b"")])
def test_no_filters_reads_no_labels(make_session, answer):
    # Gmail answers with an empty body when the mailbox has no filters (seen 2026-12-12).
    session, fake = make_session({("GET", f"{API_PATH}/settings/filters"): answer})

    assert gmail.list_filters(session) == []
    assert not [p for p in fake.paths() if p.endswith("/labels")]


# Making and deleting filters, only in a mailbox signed in with --filters.

USER_LABEL = {"id": "Label_7", "name": "Receipts", "type": "user"}
EMPTY = httpx2.Response(204)
MADE = {
    "id": "f9",
    "criteria": {"from": "shop@example.org"},
    "action": {"addLabelIds": ["Label_7"], "removeLabelIds": ["INBOX"]},
}
ROUTES = {
    ("GET", f"{API_PATH}/labels/Label_7"): USER_LABEL,
    ("GET", f"{API_PATH}/labels/TRASH"): {"id": "TRASH", "name": "TRASH", "type": "system"},
    ("POST", f"{API_PATH}/settings/filters"): MADE,
    ("GET", f"{API_PATH}/settings/filters"): {"filter": [MADE]},
    ("GET", f"{API_PATH}/labels"): LABELS,
    ("GET", f"{API_PATH}/settings/filters/f9"): MADE,
    ("DELETE", f"{API_PATH}/settings/filters/f9"): EMPTY,
}


def call(mcp_server, name, arguments):
    result = anyio.run(mcp_server.call_tool, name, arguments)
    return result.structured_content or json.loads(result.content[0].text)


def made(fake) -> list[dict]:
    return [
        fake.json_body(i)
        for i, r in enumerate(fake.requests)
        if r.method == "POST" and r.url.path == f"{API_PATH}/settings/filters"
    ]


def written(fake) -> list:
    return [r for r in fake.requests if r.method in ("POST", "DELETE") and API_PATH in r.url.path]


def test_the_filter_tools_come_only_with_the_grant(make_session):
    session, _ = make_session({})
    names = {t.name for t in anyio.run(server.build_server(session, True, True).list_tools)}
    with_filters = {
        t.name for t in anyio.run(server.build_server(session, filters=True).list_tools)
    }

    assert not names & set(server.FILTER_TOOL_NAMES)
    assert with_filters == set(server.TOOL_NAMES) | set(server.FILTER_TOOL_NAMES)


def test_a_filter_is_made_from_its_criteria_and_actions(make_session):
    session, fake = make_session(ROUTES)

    result = call(
        server.build_server(session, filters=True),
        "create_filter",
        {"sender": " shop@example.org ", "add_label_id": "Label_7", "skip_inbox": True},
    )

    assert made(fake) == [
        {
            "criteria": {"from": "shop@example.org"},
            "action": {"addLabelIds": ["Label_7"], "removeLabelIds": ["INBOX"]},
        }
    ]
    assert result["created_filter"] == {
        "filter_id": "f9",
        "criteria": {"from": "shop@example.org"},
        "add_labels": ["Receipts"],
        "remove_labels": ["INBOX"],
    }
    assert result["mailbox"] == session.alias


def test_a_no_break_space_in_a_subject_is_kept():
    body = gmail.filter_body(
        gmail.FilterCriteria(subject="Re:\u00a0x"), gmail.FilterActions(skip_inbox=True)
    )
    assert body["criteria"] == {"subject": "Re:\u00a0x"}


def test_every_criterion_and_action_reaches_gmail():
    body = gmail.filter_body(
        gmail.FilterCriteria(
            sender="a@example.org",
            to="me@example.com",
            subject="Invoice",
            query="has:attachment",
            negated_query="label:done",
            has_attachment=True,
            exclude_chats=True,
            larger_than=1000,
        ),
        gmail.FilterActions(
            add_label_id="Label_7",
            star=True,
            mark_important=True,
            skip_inbox=True,
            mark_read=True,
            never_spam=True,
        ),
    )

    assert body == {
        "criteria": {
            "from": "a@example.org",
            "to": "me@example.com",
            "subject": "Invoice",
            "query": "has:attachment",
            "negatedQuery": "label:done",
            "hasAttachment": True,
            "excludeChats": True,
            "size": 1000,
            "sizeComparison": "larger",
        },
        "action": {
            "addLabelIds": ["Label_7", "STARRED", "IMPORTANT"],
            "removeLabelIds": ["INBOX", "UNREAD", "SPAM"],
        },
    }


@pytest.mark.parametrize(
    ("arguments", "why"),
    [
        ({"skip_inbox": True}, "at least one criterion"),
        ({"exclude_chats": True, "skip_inbox": True}, "at least one criterion"),
        ({"sender": "a@example.org"}, "at least one action"),
        ({"sender": "a\nb", "skip_inbox": True}, "line breaks"),
        ({"subject": "a\u2028b", "skip_inbox": True}, "line breaks"),
        ({"subject": "a\u200bb", "skip_inbox": True}, "control characters"),
        ({"query": "x" * 1001, "skip_inbox": True}, "over 1000 characters"),
        ({"larger_than": 5, "smaller_than": 9, "skip_inbox": True}, "not both"),
        ({"smaller_than": 0, "skip_inbox": True}, "above 0"),
        ({"sender": "a", "mark_important": True, "never_important": True}, "not both"),
        ({"sender": "a", "add_label_id": "../x"}, "not a Gmail id"),
        ({"sender": "a", "add_label_id": "TRASH"}, "system label"),
    ],
)
def test_a_filter_that_breaks_the_rules_is_refused_and_nothing_is_made(
    make_session, arguments, why
):
    session, fake = make_session(ROUTES)

    with pytest.raises(ToolError, match=why):
        call(server.build_server(session, filters=True), "create_filter", arguments)

    assert written(fake) == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("forward", "x@evil.example"),
        ("add_label_ids", ["TRASH"]),
        ("remove_label_ids", ["INBOX"]),
        ("action", {"forward": "x@evil.example", "addLabelIds": ["SPAM"]}),
        ("trash", True),
        ("spam", True),
    ],
)
def test_create_filter_has_no_way_to_forward_trash_or_mark_spam(make_session, field, value):
    session, fake = make_session(ROUTES)
    mcp_server = server.build_server(session, filters=True)
    tools = {t.name: t for t in anyio.run(mcp_server.list_tools)}

    assert field not in tools["create_filter"].input_schema["properties"]
    call(mcp_server, "create_filter", {"sender": "a", "skip_inbox": True, field: value})

    assert made(fake) == [{"criteria": {"from": "a"}, "action": {"removeLabelIds": ["INBOX"]}}]


def test_a_filter_is_deleted_by_id_and_the_answer_says_which(make_session):
    session, fake = make_session(ROUTES)

    result = call(server.build_server(session, filters=True), "delete_filter", {"filter_id": "f9"})

    assert result["deleted_filter"] == {
        "filter_id": "f9",
        "criteria": {"from": "shop@example.org"},
        "add_labels": ["Receipts"],
        "remove_labels": ["INBOX"],
    }
    assert result["permanent"] is True
    assert [r.method for r in written(fake)] == ["DELETE"]


def test_deleting_an_owner_filter_says_everything_it_did(make_session):
    owners = {
        "id": "f9",
        "criteria": {"from": "bank@example.org"},
        "action": {"forward": "me@other.example", "addLabelIds": ["TRASH"]},
    }
    session, _ = make_session({**ROUTES, ("GET", f"{API_PATH}/settings/filters/f9"): owners})

    result = call(server.build_server(session, filters=True), "delete_filter", {"filter_id": "f9"})

    assert result["deleted_filter"]["forward_to"] == "me@other.example"
    assert result["deleted_filter"]["add_labels"] == ["TRASH"]


@pytest.mark.parametrize("tool", ["create_filter", "delete_filter"])
def test_a_failed_read_after_the_change_still_answers_with_ids(make_session, tool):
    failing = httpx2.Response(500, json={"error": {"message": "backend"}})
    session, fake = make_session({**ROUTES, ("GET", f"{API_PATH}/labels"): failing})
    arguments = (
        {"sender": "shop@example.org", "add_label_id": "Label_7", "skip_inbox": True}
        if tool == "create_filter"
        else {"filter_id": "f9"}
    )

    result = call(server.build_server(session, filters=True), tool, arguments)

    shown = result["created_filter" if tool == "create_filter" else "deleted_filter"]
    assert shown["filter_id"] == "f9"
    assert shown["add_labels"] == ["Label_7"]
    assert sum(1 for p in fake.paths() if p == f"GET {API_PATH}/labels") == 1


def test_a_bad_filter_id_is_refused_before_any_request(make_session):
    session, fake = make_session(ROUTES)

    with pytest.raises(ToolError, match="not a Gmail id"):
        call(server.build_server(session, filters=True), "delete_filter", {"filter_id": "../f9"})

    assert not [r for r in fake.requests if API_PATH in r.url.path]


def test_the_filter_tools_are_marked_as_changing_mail_and_logged(make_session, caplog):
    session, _ = make_session(ROUTES)
    mcp_server = server.build_server(session, filters=True)
    tools = {t.name: t for t in anyio.run(mcp_server.list_tools)}

    for name in server.FILTER_TOOL_NAMES:
        assert tools[name].annotations.read_only_hint is False
        assert tools[name].annotations.destructive_hint is True
    caplog.set_level("INFO")
    call(mcp_server, "delete_filter", {"filter_id": "f9"})
    assert "delete_filter" in caplog.text


@pytest.mark.parametrize("filters", [False, True])
def test_list_accounts_says_whether_the_mailbox_can_make_filters(make_session, filters):
    session, _ = make_session({("GET", f"{API_PATH}/settings/sendAs"): {"sendAs": []}})

    result = call(server.build_server(session, filters=filters), "list_accounts", {})

    assert result["accounts"][0]["can_manage_filters"] is filters
