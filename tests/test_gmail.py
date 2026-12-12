import base64
import email
import email.policy

import httpx2
import pytest
from conftest import API_PATH, FAILED_FROM_READS, b64

from gmail_mcp import gmail


def headers(**values):
    return [{"name": k.replace("_", "-"), "value": v} for k, v in values.items()]


def test_access_token_is_refreshed_once_then_cached(make_session):
    session, fake = make_session({("GET", f"{API_PATH}/labels"): {"labels": []}})

    gmail.list_labels(session)
    gmail.list_labels(session)

    assert fake.paths().count("POST /token") == 1
    assert fake.form(0)["grant_type"] == "refresh_token"
    assert fake.requests[1].headers["Authorization"] == "Bearer at-1"


def test_expired_access_token_is_refreshed_again(make_session):
    now = [1000.0]
    session, fake = make_session(
        {("GET", f"{API_PATH}/labels"): {"labels": []}}, clock=lambda: now[0]
    )
    gmail.list_labels(session)
    now[0] += 3600
    gmail.list_labels(session)

    assert fake.paths().count("POST /token") == 2


def test_api_error_carries_googles_reason(make_session):

    session, _ = make_session(
        {
            ("GET", f"{API_PATH}/labels"): httpx2.Response(
                403, json={"error": {"message": "Request had insufficient authentication scopes."}}
            )
        }
    )

    with pytest.raises(gmail.GmailError, match="insufficient authentication scopes"):
        gmail.list_labels(session)


def test_search_returns_latest_message_headers_per_thread(make_session):
    session, fake = make_session(
        {
            ("GET", f"{API_PATH}/threads"): {"threads": [{"id": "t1"}]},
            ("GET", f"{API_PATH}/threads/t1"): {
                "id": "t1",
                "messages": [
                    {"id": "m1", "threadId": "t1", "payload": {"headers": headers(Subject="Old")}},
                    {
                        "id": "m2",
                        "threadId": "t1",
                        "snippet": "hi",
                        "payload": {
                            "headers": headers(From="a@example.org", Subject="New"),
                            "parts": [{"partId": "0"}, {"partId": "1", "filename": "a.pdf"}],
                        },
                    },
                ],
            },
        }
    )

    results = gmail.search_threads(session, "from:a", 500).items

    assert results == [
        {
            "thread_id": "t1",
            "message_count": 2,
            "latest": {
                "message_id": "m2",
                "thread_id": "t1",
                "labels": [],
                "snippet": "hi",
                "from": "a@example.org",
                "reply_to": "",
                "to": "",
                "cc": "",
                "subject": "New",
                "date": "",
                "attachments": ["a.pdf"],
            },
        }
    ]
    listing = fake.requests[1].url.params
    assert listing["q"] == "from:a"
    assert listing["maxResults"] == str(gmail.MAX_RESULTS_CAP)
    assert dict(fake.requests[2].url.params) == gmail.THREAD_SUMMARIES


def test_reply_draft_threads_under_the_original_and_sends_from_this_mailbox(make_session):
    session, fake = make_session(
        {
            ("GET", f"{API_PATH}/messages/m1"): {
                "id": "m1",
                "threadId": "t1",
                "payload": {
                    "headers": headers(Message_ID="<m1@x>", References="<m0@x>", Subject="Plans")
                },
            },
            ("POST", f"{API_PATH}/drafts"): {"id": "d1", "message": {"id": "m9", "threadId": "t1"}},
        },
        address="me@example.com",
    )

    result = gmail.create_draft(
        session, ["a@example.org"], "", "Sounds good", reply_to_message_id="m1"
    )

    body = fake.json_body(len(fake.requests) - 1)
    assert body["message"]["threadId"] == "t1"
    raw = body["message"]["raw"]
    message = email.message_from_bytes(
        base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)), policy=email.policy.default
    )
    assert message["From"] is None, "Gmail writes From itself"
    assert message["Subject"] == "Re: Plans"
    assert message["In-Reply-To"] == "<m1@x>"
    assert message["References"] == "<m0@x> <m1@x>"
    assert result["draft_id"] == "d1"
    assert result["from"] == "me@example.com"


def test_only_reads_and_draft_creation_reach_the_api(make_session):
    session, fake = make_session(
        {
            ("GET", f"{API_PATH}/drafts"): {"drafts": [{"id": "d1"}]},
            ("GET", f"{API_PATH}/drafts/d1"): {"id": "d1", "message": {"id": "m1", "payload": {}}},
            ("POST", f"{API_PATH}/drafts"): {"id": "d2", "message": {}},
        }
    )
    gmail.list_drafts(session, 5)
    gmail.get_draft(session, "d1")
    gmail.create_draft(session, ["a@example.org"], "Hi", "Body")

    api_calls = [p for p in fake.paths() if API_PATH in p]
    assert all(p.startswith("GET ") or p == f"POST {API_PATH}/drafts" for p in api_calls)


@pytest.mark.parametrize(
    "bad_id", ["../../../../v1/users/other@example.com/messages/abc", "a/b", "a?b", "", "x" * 200]
)
def test_ids_that_could_leave_the_endpoint_are_refused_before_any_request(make_session, bad_id):
    session, fake = make_session({})

    for call in (gmail.get_thread, gmail.get_message, gmail.get_draft):
        with pytest.raises(gmail.GmailError, match="not a Gmail id"):
            call(session, bad_id)
    assert fake.requests == []


def test_folded_reply_headers_are_unfolded_into_the_draft(make_session):
    session, fake = make_session(
        {
            ("GET", f"{API_PATH}/messages/m1"): {
                "id": "m1",
                "threadId": "t1",
                "payload": {
                    "headers": headers(
                        Message_ID="<m1@x>", References="<a@x>\r\n <b@x>", Subject="Long\r\n plans"
                    )
                },
            },
            ("POST", f"{API_PATH}/drafts"): {"id": "d1", "message": {}},
        }
    )

    result = gmail.create_draft(session, ["a@example.org"], "", "ok", reply_to_message_id="m1")

    assert result["subject"] == "Re: Long plans"
    raw = fake.json_body(len(fake.requests) - 1)["message"]["raw"]
    message = email.message_from_bytes(
        base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)), policy=email.policy.default
    )
    assert message["References"] == "<a@x> <b@x> <m1@x>"


def test_concurrent_calls_share_one_token_refresh(make_session):
    import threading

    session, fake = make_session({("GET", f"{API_PATH}/labels"): {"labels": []}})
    threads = [threading.Thread(target=gmail.list_labels, args=(session,)) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert fake.paths().count("POST /token") == 1


def test_session_repr_hides_tokens(make_session):
    session, _ = make_session({("GET", f"{API_PATH}/labels"): {"labels": []}})
    gmail.list_labels(session)

    assert "rt-1" not in repr(session)
    assert "at-1" not in repr(session)


def plain(message_id: str, text: str) -> dict:
    return {"id": message_id, "payload": {"mimeType": "text/plain", "body": {"data": b64(text)}}}


def test_a_long_thread_keeps_its_newest_bodies_and_marks_the_rest_truncated():
    messages = [plain("old", "a" * 30), plain("mid", "b" * 30), plain("new", "c" * 30)]

    shaped = gmail.thread_messages(messages, budget=40)

    assert [m["message_id"] for m in shaped] == ["old", "mid", "new"]
    assert [m["body"]["text"] for m in shaped] == ["", "b" * 10, "c" * 30]
    assert [m["body"]["truncated"] for m in shaped] == [True, True, False]


def test_a_thread_within_the_budget_is_returned_whole(make_session):
    thread = {"id": "t1", "messages": [plain("m1", "one"), plain("m2", "two")]}
    session, _ = make_session({("GET", f"{API_PATH}/threads/t1"): thread})

    bodies = [m["body"] for m in gmail.get_thread(session, "t1")["messages"]]

    assert [b["text"] for b in bodies] == ["one", "two"]
    assert not any(b["truncated"] for b in bodies)


def thread_of(count: int) -> dict:
    """A search that finds one thread of `count` messages, m1 the oldest."""
    messages = [
        {"id": f"m{n}", "threadId": "t1", "payload": {"headers": headers(Subject=f"S{n}")}}
        for n in range(1, count + 1)
    ]
    return {
        ("GET", f"{API_PATH}/threads"): {"threads": [{"id": "t1"}]},
        ("GET", f"{API_PATH}/threads/t1"): {"id": "t1", "messages": messages},
    }


def test_a_search_gives_the_latest_message_alone_unless_asked(make_session):
    session, _ = make_session(thread_of(5))

    (result,) = gmail.search_threads(session, "x", 10).items

    assert result["latest"]["message_id"] == "m5"
    assert result["message_count"] == 5
    assert "earlier" not in result


def test_a_search_can_give_the_messages_before_the_latest_newest_first(make_session):
    session, fake = make_session(thread_of(5))

    (result,) = gmail.search_threads(session, "x", 10, messages_per_thread=3).items

    assert result["latest"]["message_id"] == "m5"
    assert [m["message_id"] for m in result["earlier"]] == ["m4", "m3"]
    assert result["earlier"][0]["subject"] == "S4"
    assert fake.paths().count(f"GET {API_PATH}/threads/t1") == 1, "one fetch, as before"


@pytest.mark.parametrize(("count", "earlier"), [(0, []), (1, []), (2, ["m1"])])
def test_a_short_thread_gives_what_it_has(make_session, count, earlier):
    session, _ = make_session(thread_of(count))

    (result,) = gmail.search_threads(session, "x", 10, messages_per_thread=5).items

    assert [m["message_id"] for m in result["earlier"]] == earlier


@pytest.mark.parametrize("count", [0, 6, -1])
def test_messages_per_thread_outside_one_to_five_is_refused_before_any_request(make_session, count):
    session, fake = make_session(thread_of(5))

    with pytest.raises(gmail.GmailError, match="from 1 to 5"):
        gmail.search_threads(session, "x", 10, messages_per_thread=count)

    assert fake.requests == []


def test_search_results_keep_the_listing_order_when_fetched_together(make_session):
    ids = [f"t{n}" for n in range(20)]
    routes = {("GET", f"{API_PATH}/threads"): {"threads": [{"id": i} for i in ids]}}
    for i in ids:
        routes[("GET", f"{API_PATH}/threads/{i}")] = {"messages": [{"id": f"m-{i}"}]}
    session, fake = make_session(routes)

    results = gmail.search_threads(session, "x", 20).items

    assert [r["thread_id"] for r in results] == ids
    assert [r["latest"]["message_id"] for r in results] == [f"m-{i}" for i in ids]
    assert fake.paths().count("POST /token") == 1


def test_an_updated_draft_has_no_from_and_answers_with_the_one_gmail_wrote(make_session):
    draft = {"id": "d1", "message": {"id": "m1", "threadId": "t1", "payload": {"headers": []}}}
    session, fake = make_session(
        {
            ("GET", f"{API_PATH}/drafts/d1"): draft,
            ("PUT", f"{API_PATH}/drafts/d1"): {
                "id": "d1",
                "message": {"id": "m2", "threadId": "t1"},
            },
        }
    )
    fake.written_from = "Ada Example <me@example.com>"

    result = gmail.update_draft(session, "d1", ["a@example.org"], "Hi", "x")

    raw = fake.json_body(len(fake.requests) - 1)["message"]["raw"]
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    assert "From:" not in data.decode()
    assert result["from"] == "Ada Example <me@example.com>"
    assert [r.url.path for r in fake.read_back] == [f"{API_PATH}/messages/m2"]


@pytest.mark.parametrize("failure", FAILED_FROM_READS)
def test_a_draft_that_was_made_is_reported_even_if_its_sender_cannot_be_read(make_session, failure):
    session, fake = make_session(
        {("POST", f"{API_PATH}/drafts"): {"id": "d1", "message": {"id": "m1", "threadId": "t1"}}}
    )
    fake.written_from = failure

    result = gmail.create_draft(session, ["a@example.org"], "Hi", "x")

    assert (result["draft_id"], result["from"]) == ("d1", "me@example.com")
    assert result["from_unconfirmed"] is True
    assert fake.paths().count(f"POST {API_PATH}/drafts") == 1
    assert (len(fake.read_back), fake.waits) == (1, [])


@pytest.mark.parametrize("failure", FAILED_FROM_READS)
def test_a_draft_that_was_replaced_is_reported_even_if_its_sender_cannot_be_read(
    make_session, failure
):
    draft = {"id": "d1", "message": {"id": "m1", "threadId": "t1", "payload": {"headers": []}}}
    replaced = {"id": "d1", "message": {"id": "m2", "threadId": "t1"}}
    session, fake = make_session(
        {("GET", f"{API_PATH}/drafts/d1"): draft, ("PUT", f"{API_PATH}/drafts/d1"): replaced}
    )
    fake.written_from = failure

    result = gmail.update_draft(session, "d1", ["a@example.org"], "Hi", "x")

    assert (result["message_id"], result["from"]) == ("m2", "me@example.com")
    assert result["from_unconfirmed"] is True
    assert fake.paths().count(f"PUT {API_PATH}/drafts/d1") == 1


def test_a_search_hands_back_the_token_for_its_next_page(make_session):
    session, fake = make_session(
        {("GET", f"{API_PATH}/threads"): {"threads": [], "nextPageToken": "tok-2"}}
    )

    page = gmail.search_threads(session, "x", 10)

    assert page.next_page_token == "tok-2"
    assert "pageToken" not in dict(fake.requests[-1].url.params), "the first page sends none"


def test_a_search_continues_from_a_page_token(make_session):
    session, fake = make_session({("GET", f"{API_PATH}/threads"): {"threads": []}})

    page = gmail.search_threads(session, "x", 10, "tok-2")

    assert dict(fake.requests[-1].url.params) == {
        "q": "x",
        "maxResults": "10",
        "pageToken": "tok-2",
    }
    assert page.next_page_token == "", "the last page has no token"


def test_drafts_take_a_query_and_page_like_a_search(make_session):
    session, fake = make_session(
        {("GET", f"{API_PATH}/drafts"): {"drafts": [], "nextPageToken": "d-2"}}
    )

    first = gmail.list_drafts(session, 5)
    assert dict(fake.requests[-1].url.params) == {"maxResults": "5"}, "no query, no token"

    page = gmail.list_drafts(session, 5, "subject:x", "d-1")

    assert dict(fake.requests[-1].url.params) == {
        "maxResults": "5",
        "q": "subject:x",
        "pageToken": "d-1",
    }
    assert first.next_page_token == page.next_page_token == "d-2"


@pytest.mark.parametrize("token", ["", " ", "a b", "tok\n", "x" * 3000, 7, ["t"]])
def test_a_page_token_that_cannot_be_one_is_refused_before_any_request(make_session, token):
    session, fake = make_session({})

    with pytest.raises(gmail.GmailError, match="page token"):
        gmail.search_threads(session, "x", 10, token)
    with pytest.raises(gmail.GmailError, match="page token"):
        gmail.list_drafts(session, 10, "", token)

    assert not [p for p in fake.paths() if API_PATH in p]
