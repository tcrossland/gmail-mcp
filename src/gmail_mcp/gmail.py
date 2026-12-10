"""The Gmail REST calls this server makes, and the shaping of their results.

Only GET requests and `drafts.create` exist here. There is deliberately no call that sends,
deletes, trashes, labels or modifies mail.
"""

import re
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import httpx2

from . import mime, oauth

API = "https://gmail.googleapis.com/gmail/v1/users/me"
SUMMARY_HEADERS = ("From", "To", "Cc", "Subject", "Date")
MAX_RESULTS_CAP = 50
# A thread's bodies together. Past this, older messages come back cut short or empty, each
# marked truncated; `get_message` still reads one of them up to its own limit.
MAX_THREAD_CHARS = 100_000
# Requests in flight at once when a listing's entries are fetched one by one.
FETCH_WORKERS = 8
# Gmail message, thread and draft ids: letters, digits, hyphen, underscore. Checked before an id
# goes into a URL path, so an argument can't walk the path to another endpoint or user.
ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


class GmailError(Exception):
    """A Gmail API call failed; the message carries Google's reason."""


@dataclass
class Session:
    """One mailbox's credentials and a cached access token. Thread-safe."""

    alias: str
    address: str
    client: oauth.Client
    refresh_token: str = field(repr=False)
    http: httpx2.Client
    clock: Callable[[], float] = oauth.wall_clock
    _token: oauth.AccessToken | None = field(default=None, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def access_token(self) -> str:
        with self._lock:
            now = self.clock()
            if not oauth.is_fresh(self._token, now):
                self._token = oauth.refresh_access_token(
                    self.http, self.client, self.refresh_token, now
                )
            return self._token.token

    def granted_scope(self) -> str:
        """The scopes Google reports for this mailbox's grant, space-separated; empty if it
        reported none."""
        self.access_token()
        with self._lock:
            return self._token.scope if self._token else ""

    def request(self, method: str, path: str, **kwargs) -> dict:
        headers = {"Authorization": f"Bearer {self.access_token()}"}
        response = self.http.request(method, f"{API}{path}", headers=headers, **kwargs)
        if response.status_code >= 400:
            try:
                reason = response.json()["error"]["message"]
            except ValueError, KeyError, TypeError:
                reason = f"HTTP {response.status_code}"
            raise GmailError(reason)
        try:
            return response.json()
        except ValueError:
            raise GmailError("Gmail returned a response that isn't JSON") from None


def _id(value: str) -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise GmailError(f"not a Gmail id: {value!r}")
    return value


def _unfold(value: str | None) -> str | None:
    """A header value from Gmail on one line, as a new header needs it."""
    return " ".join(value.split()) if value else value


def _cap(n: int) -> int:
    return max(1, min(n, MAX_RESULTS_CAP))


def message_summary(message: dict) -> dict:
    headers = mime.headers_of(message.get("payload", {}))
    return {
        "message_id": message.get("id"),
        "thread_id": message.get("threadId"),
        "labels": message.get("labelIds", []),
        "snippet": message.get("snippet", ""),
        **{name.lower(): headers.get(name.lower(), "") for name in SUMMARY_HEADERS},
    }


def message_full(message: dict, limit: int = mime.MAX_BODY_CHARS) -> dict:
    body = mime.body_text(message.get("payload", {}), limit)
    return {**message_summary(message), "body": body}


def thread_messages(messages: list[dict], budget: int = MAX_THREAD_CHARS) -> list[dict]:
    """Each message in full, in the order given, within one budget of body characters.

    The budget is spent from the newest message back, since a reply needs the latest ones.
    """
    shaped = []
    for message in reversed(messages):
        full = message_full(message, max(0, min(mime.MAX_BODY_CHARS, budget)))
        budget -= len(full["body"]["text"])
        shaped.append(full)
    return shaped[::-1]


def _fetch_each(session: Session, paths: list[str]) -> list[dict]:
    """The metadata of each path, in order, a few requests at a time."""
    params = {"format": "metadata", "metadataHeaders": list(SUMMARY_HEADERS)}
    if not paths:
        return []
    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        return list(pool.map(lambda path: session.request("GET", path, params=params), paths))


def get_profile(session: Session) -> dict:
    return session.request("GET", "/profile")


def search_threads(session: Session, query: str, max_results: int) -> list[dict]:
    listing = session.request(
        "GET", "/threads", params={"q": query, "maxResults": _cap(max_results)}
    )
    ids = [_id(item["id"]) for item in listing.get("threads", [])]
    results = []
    threads = _fetch_each(session, [f"/threads/{i}" for i in ids])
    for thread_id, thread in zip(ids, threads, strict=True):
        messages = thread.get("messages", [])
        latest = message_summary(messages[-1]) if messages else {}
        results.append({"thread_id": thread_id, "message_count": len(messages), "latest": latest})
    return results


def get_thread(session: Session, thread_id: str) -> dict:
    thread = session.request("GET", f"/threads/{_id(thread_id)}", params={"format": "full"})
    return {
        "thread_id": thread.get("id"),
        "messages": thread_messages(thread.get("messages", [])),
    }


def get_message(session: Session, message_id: str) -> dict:
    return message_full(
        session.request("GET", f"/messages/{_id(message_id)}", params={"format": "full"})
    )


def list_labels(session: Session) -> list[dict]:
    labels = session.request("GET", "/labels").get("labels", [])
    return [{"id": lab["id"], "name": lab["name"], "type": lab.get("type")} for lab in labels]


def create_draft(
    session: Session,
    to: Sequence[str],
    subject: str,
    body: str,
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    reply_to_message_id: str | None = None,
) -> dict:
    """Create a draft from this mailbox's address; with a message id, as a reply in its thread."""
    thread_id = in_reply_to = references = None
    if reply_to_message_id:
        original = session.request(
            "GET",
            f"/messages/{_id(reply_to_message_id)}",
            params={
                "format": "metadata",
                "metadataHeaders": ["Message-ID", "References", "Subject"],
            },
        )
        headers = mime.headers_of(original.get("payload", {}))
        thread_id = original.get("threadId")
        in_reply_to = _unfold(headers.get("message-id"))
        references = (
            " ".join(filter(None, [_unfold(headers.get("references")), in_reply_to])) or None
        )
        subject = subject or mime.reply_subject(_unfold(headers.get("subject")) or "")
    raw = mime.build_raw_message(
        session.address, to, subject, body, cc, bcc, in_reply_to, references
    )
    message = {"raw": raw, **({"threadId": thread_id} if thread_id else {})}
    draft = session.request("POST", "/drafts", json={"message": message})
    return {
        "draft_id": draft.get("id"),
        "message_id": draft.get("message", {}).get("id"),
        "thread_id": draft.get("message", {}).get("threadId"),
        "from": session.address,
        "to": list(to),
        "subject": subject,
    }


def list_drafts(session: Session, max_results: int) -> list[dict]:
    listing = session.request("GET", "/drafts", params={"maxResults": _cap(max_results)})
    ids = [_id(item["id"]) for item in listing.get("drafts", [])]
    drafts = _fetch_each(session, [f"/drafts/{i}" for i in ids])
    return [
        {"draft_id": draft_id, **message_summary(draft.get("message", {}))}
        for draft_id, draft in zip(ids, drafts, strict=True)
    ]


def get_draft(session: Session, draft_id: str) -> dict:
    draft = session.request("GET", f"/drafts/{_id(draft_id)}", params={"format": "full"})
    return {"draft_id": draft.get("id"), **message_full(draft.get("message", {}))}
