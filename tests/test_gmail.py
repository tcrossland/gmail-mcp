import base64
import dataclasses
import email
import email.policy

import httpx2
import pytest
from conftest import API_PATH, b64

from gmail_mcp import gmail, mime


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
    import httpx2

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
                        "payload": {"headers": headers(From="a@example.org", Subject="New")},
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
            },
        }
    ]
    listing = fake.requests[1].url.params
    assert listing["q"] == "from:a"
    assert listing["maxResults"] == str(gmail.MAX_RESULTS_CAP)
    assert fake.requests[2].url.params.get_list("metadataHeaders") == list(gmail.SUMMARY_HEADERS)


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
    assert message["From"] == "me@example.com"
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


def test_a_draft_is_made_under_the_owners_name_when_one_is_set(make_session):
    session, fake = make_session(
        {("POST", f"{API_PATH}/drafts"): {"id": "d1", "message": {"id": "m1", "threadId": "t1"}}}
    )
    session = dataclasses.replace(session, name="Ada Example")

    gmail.create_draft(session, ["a@example.org"], "Hi", "x")

    raw = fake.json_body(len(fake.requests) - 1)["message"]["raw"]
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    assert "From: Ada Example <me@example.com>" in data.decode()


SEND_AS = ("GET", f"{API_PATH}/settings/sendAs")


def send_as(*entries):
    return {SEND_AS: {"sendAs": [{"sendAsEmail": a, "displayName": n} for a, n in entries]}}


def test_the_sender_name_is_the_one_gmail_holds_for_this_address(make_session):
    session, fake = make_session(
        send_as(("other@example.org", "Someone Else"), ("Me@Example.com", " Ada Example "))
    )
    assert gmail.sender_name(session) == "Ada Example"
    assert fake.paths()[-1] == f"GET {API_PATH}/settings/sendAs"


@pytest.mark.parametrize(
    "listing",
    [
        send_as(("other@example.org", "Someone Else")),
        send_as(("me@example.com", "")),
        send_as(("me@example.com", "Tom\r\nBcc: x@evil.org")),
        send_as(("me@example.com", "Tom\x01C")),
        send_as(("me@example.com", "Tom\x7fC")),
        send_as(("me@example.com", "Tom\u2028C")),
        {SEND_AS: {}},
        {SEND_AS: {"sendAs": [{"sendAsEmail": "me@example.com"}]}},
        {SEND_AS: {"sendAs": [{"sendAsEmail": "me@example.com", "displayName": 7}]}},
    ],
)
def test_there_is_no_sender_name_when_gmail_holds_none_that_can_be_used(make_session, listing):
    session, _ = make_session(listing)
    assert gmail.sender_name(session) == ""


def test_a_name_that_cannot_be_written_as_a_sender_is_not_used(make_session):
    session, _ = make_session(
        send_as(("a..b@example.com", "Ada Example")), address="a..b@example.com"
    )
    assert gmail.sender_name(session) == ""
    assert not mime.usable_sender_name("Ada \ud800", "me@example.com")
    assert mime.usable_sender_name("José, Ñandú <x@evil.org>", "me@example.com")


def test_an_updated_draft_keeps_the_owners_name(make_session):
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
    session = dataclasses.replace(session, name="Ada Example")

    gmail.update_draft(session, "d1", ["a@example.org"], "Hi", "x")

    raw = fake.json_body(len(fake.requests) - 1)["message"]["raw"]
    data = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    assert "From: Ada Example <me@example.com>" in data.decode()


def test_naming_a_session_keeps_its_token(make_session):
    session, fake = make_session({("GET", f"{API_PATH}/profile"): {}})
    session.access_token()
    named = session.with_name("Ada Example")
    gmail.get_profile(named)
    assert (named.name, session.name) == ("Ada Example", "")
    assert fake.paths().count("POST /token") == 1


def sent_mail(*senders):
    """Routes for a Sent folder whose messages, newest first, carry these From headers. Each
    has a Message-ID as Gmail writes one; give a (From, Message-ID) pair to set another, or
    None for the id to leave it out."""
    routes = {
        ("GET", f"{API_PATH}/messages"): {
            "messages": [{"id": f"s{i}"} for i in range(len(senders))]
        }
    }
    for i, entry in enumerate(senders):
        sender, written = entry if isinstance(entry, tuple) else (entry, f"<CAx{i}@mail.gmail.com>")
        headers = [{"name": "From", "value": sender}] if sender is not None else []
        if written is not None:
            headers.append({"name": "Message-ID", "value": written})
        routes[("GET", f"{API_PATH}/messages/s{i}")] = {
            "id": f"s{i}",
            "payload": {"headers": headers},
        }
    return routes


def test_the_name_on_sent_mail_is_the_newest_one_beside_this_address(make_session):
    session, fake = make_session(
        sent_mail(
            "me@example.com",
            "Someone Else <alias@example.org>",
            "Ada Example <ME@example.com>",
            "Older Name <me@example.com>",
        )
    )

    assert gmail.sent_sender_name(session) == "Ada Example"

    listing, *reads = [r for r in fake.requests if r.method == "GET"]
    assert dict(listing.url.params) == {"labelIds": "SENT", "maxResults": "50"}
    assert [r.url.path.rsplit("/", 1)[1] for r in reads] == ["s0", "s1", "s2"], "stops when found"
    assert all(r.url.params.get_list("metadataHeaders") == ["From", "Message-ID"] for r in reads)


@pytest.mark.parametrize(
    "written",
    [
        "<20261210.1234@diskstation.example.com>",
        "<abc@mail.gmail.com.example.org>",
        "<abc@notmail.gmail.com>",
        "<abc@mail.gmail.com>.nas.example>",
        7,
        "mail.gmail.com",
        "",
        None,
    ],
)
def test_a_name_on_mail_another_program_sent_as_this_address_is_passed_over(make_session, written):
    session, _ = make_session(
        sent_mail(
            ("Disk Station <me@example.com>", written),
            ("Ada Example <me@example.com>", " <CAabc@MAIL.gmail.com> "),
        )
    )
    assert gmail.sent_sender_name(session) == "Ada Example"


def test_there_is_no_name_when_only_other_programs_sent_as_this_address(make_session):
    session, _ = make_session(sent_mail(("Disk Station <me@example.com>", "<1@nas.example>")))
    assert gmail.sent_sender_name(session) == ""


def test_a_name_on_sent_mail_is_read_out_of_its_encoding(make_session):
    session, _ = make_session(sent_mail("=?UTF-8?B?Sm9zw6kgw5FhbmTDug==?= <me@example.com>"))
    assert gmail.sent_sender_name(session) == "José Ñandú"


@pytest.mark.parametrize(
    "senders",
    [
        (),
        ("me@example.com", "<me@example.com>", None),
        ("Someone Else <alias@example.org>",),
        ("Ada Example <me@example.com>, Other <other@example.org>",),
        ("Tom\x01C <me@example.com>",),
        ("not an address",),
    ],
)
def test_there_is_no_name_when_sent_mail_shows_none_for_this_address(make_session, senders):
    session, _ = make_session(sent_mail(*senders))
    assert gmail.sent_sender_name(session) == ""


def test_a_sent_message_that_cannot_be_read_is_passed_over(make_session):
    routes = sent_mail("me@example.com", "Ada Example <me@example.com>")
    routes[("GET", f"{API_PATH}/messages/s0")] = httpx2.Response(
        404, json={"error": {"message": "gone"}}
    )
    session, _ = make_session(routes)
    assert gmail.sent_sender_name(session) == "Ada Example"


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
