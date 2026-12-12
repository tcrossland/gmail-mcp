"""Gmail filters: listed in every mailbox; made and deleted in one signed in with --filters."""

from conftest import API_PATH

from gmail_mcp import gmail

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


def test_no_filters_reads_no_labels(make_session):
    session, fake = make_session({("GET", f"{API_PATH}/settings/filters"): {}})

    assert gmail.list_filters(session) == []
    assert not [p for p in fake.paths() if p.endswith("/labels")]
