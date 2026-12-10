"""Trying a Gmail request again: on 429 unless it sends, on a server error only for a GET."""

import pathlib
import re

import httpx2
import pytest
from conftest import API_PATH

from gmail_mcp import gmail

LABELS = ("GET", f"{API_PATH}/labels")
SEND = ("POST", f"{API_PATH}/messages/send")


def answers(*responses):
    """A route that gives each response in turn, then repeats the last."""
    left = list(responses)

    def route(_request):
        return left.pop(0) if len(left) > 1 else left[0]

    return route


def error(status: int, **headers) -> httpx2.Response:
    return httpx2.Response(status, json={"error": {"message": f"reason {status}"}}, headers=headers)


def calls(fake, method: str, path: str) -> int:
    return fake.paths().count(f"{method} {API_PATH}{path}")


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_a_get_is_tried_again_and_succeeds(make_session, status):
    session, fake = make_session({LABELS: answers(error(status), {"labels": []})})

    assert session.request("GET", "/labels") == {"labels": []}
    assert calls(fake, "GET", "/labels") == 2
    assert fake.waits == [1.0]


def test_the_third_failure_surfaces_googles_reason(make_session):
    session, fake = make_session({LABELS: answers(error(503))})

    with pytest.raises(gmail.GmailError, match="reason 503"):
        session.request("GET", "/labels")

    assert calls(fake, "GET", "/labels") == 3
    assert fake.waits == [1.0, 2.0]


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_a_post_answered_with_a_server_error_is_not_tried_again(make_session, status):
    session, fake = make_session({SEND: answers(error(status), {"id": "m1"})})

    with pytest.raises(gmail.GmailError, match=f"reason {status}"):
        session.request("POST", "/messages/send", json={"raw": "x"})

    assert calls(fake, "POST", "/messages/send") == 1
    assert fake.waits == []


def test_a_post_refused_as_too_many_is_tried_again(make_session):
    drafts = ("POST", f"{API_PATH}/drafts")
    session, fake = make_session({drafts: answers(error(429), {"id": "d1"})})

    assert session.request("POST", "/drafts", json={"message": {}}) == {"id": "d1"}
    assert calls(fake, "POST", "/drafts") == 2


@pytest.mark.parametrize("path", ["/messages/send", "/drafts/send"])
@pytest.mark.parametrize("status", [429, 503])
def test_a_send_is_never_tried_again(make_session, path, status):
    session, fake = make_session({("POST", API_PATH + path): answers(error(status), {"id": "m1"})})

    with pytest.raises(gmail.GmailError, match=f"reason {status}"):
        session.request("POST", path, json={})

    assert calls(fake, "POST", path) == 1
    assert fake.waits == []


def test_every_request_that_sends_is_one_never_tried_again():
    source = pathlib.Path(gmail.__file__).read_text()
    sends = set(re.findall(r'session\.request\(\s*"POST",\s*"([^"]*send[^"]*)"', source))

    assert sends == gmail.SEND_PATHS


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_another_refusal_is_not_tried_again(make_session, status):
    session, fake = make_session({LABELS: answers(error(status), {"labels": []})})

    with pytest.raises(gmail.GmailError, match=f"reason {status}"):
        session.request("GET", "/labels")

    assert calls(fake, "GET", "/labels") == 1
    assert fake.waits == []


@pytest.mark.parametrize(
    ("asked", "waited"),
    [("3", 3.0), ("0", 0.0), ("120", 8.0), ("Wed, 21 Oct 2026 07:28:00 GMT", 1.0), ("-5", 1.0)],
)
def test_the_wait_follows_retry_after_up_to_a_limit(make_session, asked, waited):
    refused = error(429, **{"Retry-After": asked})
    session, fake = make_session({LABELS: answers(refused, {"labels": []})})

    session.request("GET", "/labels")

    assert fake.waits == [waited]


def test_a_session_under_a_name_keeps_its_wait(make_session):
    session, fake = make_session({LABELS: answers(error(429), {"labels": []})})

    session.with_name("Ada Example").request("GET", "/labels")

    assert fake.waits == [1.0]
