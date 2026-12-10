"""Each result that names a thread or a draft links to its page in Gmail."""

import json

import anyio
from conftest import API_PATH

from gmail_mcp import gmail, server

OPEN = "https://mail.google.com/mail/?authuser=me@example.com#all/"
MESSAGE = {"id": "1a2b", "threadId": "1a2a", "payload": {"headers": []}}


def call(session, name, arguments):
    result = anyio.run(server.build_server(session).call_tool, name, arguments)
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def test_a_message_links_to_its_thread(make_session):
    session, _ = make_session({("GET", f"{API_PATH}/messages/1a2b"): MESSAGE})

    assert call(session, "get_message", {"message_id": "1a2b"})["view_url"] == OPEN + "1a2a"


def test_a_thread_has_one_link_and_its_messages_none(make_session):
    thread = {"id": "1a2a", "messages": [MESSAGE, MESSAGE]}
    session, _ = make_session({("GET", f"{API_PATH}/threads/1a2a"): thread})

    result = call(session, "get_thread", {"thread_id": "1a2a"})

    assert result["view_url"] == OPEN + "1a2a"
    assert all("view_url" not in message for message in result["messages"])


def test_each_search_result_links_to_its_thread(make_session):
    routes = {
        ("GET", f"{API_PATH}/threads"): {"threads": [{"id": "1a2a"}, {"id": "ff"}]},
        ("GET", f"{API_PATH}/threads/1a2a"): {"id": "1a2a", "messages": [MESSAGE]},
        ("GET", f"{API_PATH}/threads/ff"): {"id": "ff", "messages": []},
    }
    session, _ = make_session(routes)

    found = call(session, "search_threads", {"query": "x"})["threads"]

    assert [t["view_url"] for t in found] == [OPEN + "1a2a", OPEN + "ff"]
    assert "view_url" not in found[0]["latest"]


def test_a_draft_links_to_itself_open_for_editing(make_session):
    draft = {"id": "r-77", "message": MESSAGE}
    session, _ = make_session({("GET", f"{API_PATH}/drafts/r-77"): draft})

    result = call(session, "get_draft", {"draft_id": "r-77"})

    assert result["view_url"] == (
        "https://mail.google.com/mail/?authuser=me@example.com"
        f"#all?compose=thread-f:{0x1A2A}%2Bmsg-a:r-77"
    )


def test_a_draft_whose_thread_id_is_not_a_number_links_to_the_thread():
    linked = gmail.linked("me@example.com", {"draft_id": "r-77", "thread_id": "t1"})

    assert linked["view_url"] == OPEN + "t1"


def test_nothing_that_is_not_an_id_goes_into_a_link():
    odd = {"thread_id": "1a/../x?y", "draft_id": "r 7"}

    assert gmail.linked("me@example.com", odd) == odd
    assert gmail.linked("me@example.com", {"thread_id": None}) == {"thread_id": None}


def test_an_address_is_escaped_in_a_link():
    linked = gmail.linked("a+b&c#d@example.com", {"thread_id": "1a"})

    assert (
        linked["view_url"]
        == "https://mail.google.com/mail/?authuser=a%2Bb%26c%23d@example.com#all/1a"
    )


def test_a_sent_draft_links_to_its_thread_not_to_the_draft_that_is_gone():
    sent = {"sent": True, "draft_id": "r-77", "thread_id": "1a2a"}

    assert gmail.linked("me@example.com", sent)["view_url"] == OPEN + "1a2a"


def test_a_sent_message_links_to_its_thread(make_session):
    routes = {("POST", f"{API_PATH}/messages/send"): {"id": "1a2b", "threadId": "1a2a"}}
    session, _ = make_session(routes)

    result = anyio.run(
        server.build_server(session, send=True).call_tool,
        "send_message",
        {"to": "a@example.org", "subject": "Hi", "body": "Hello"},
    )

    assert json.loads(result.content[0].text)["view_url"] == OPEN + "1a2a"
