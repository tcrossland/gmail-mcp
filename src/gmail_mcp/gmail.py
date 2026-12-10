"""The Gmail REST calls this server makes, and the shaping of their results.

The first part reads mail and creates drafts, and is all a mailbox gets by default. The calls
under "Changing mail" label, trash, mark spam, manage labels and edit drafts; the server
offers them only for a mailbox signed in with --manage. There is deliberately no call that
sends mail, and none that deletes a received or sent message: the only deletes are of a draft
and of a label.
"""

import email.utils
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
# Gmail's limit on label ids in one modify request.
MAX_LABELS_PER_CHANGE = 100
# Gmail's limit on a label's name.
MAX_LABEL_NAME_CHARS = 225
# Labels with their own calls, so a label change can't trash mail or mark it spam by accident.
OWN_TOOL_LABELS = frozenset({"TRASH", "SPAM"})
THREADS, MESSAGES = "threads", "messages"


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
        if method == "DELETE" and not response.content:  # a delete answers with no body
            return {}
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


# Changing mail. Offered only for a mailbox signed in with --manage.


def _label_ids(values: Sequence[str]) -> list[str]:
    ids = [_id(value) for value in values]
    if not ids:
        raise GmailError("give at least one label id; list_labels shows them")
    if len(ids) > MAX_LABELS_PER_CHANGE:
        raise GmailError(f"at most {MAX_LABELS_PER_CHANGE} label ids in one call")
    own = sorted(OWN_TOOL_LABELS & {value.upper() for value in ids})
    if own:
        raise GmailError(
            f"{', '.join(own)} can't be changed as a label: use the trash or spam tools"
        )
    return ids


def _changed(kind: str, item: dict) -> dict:
    """What a change left: a message's labels, or those of each message in a thread."""
    if kind == MESSAGES:
        return {
            "message_id": item.get("id"),
            "thread_id": item.get("threadId"),
            "labels": item.get("labelIds", []),
        }
    messages = [
        {"message_id": m.get("id"), "labels": m.get("labelIds", [])}
        for m in item.get("messages", [])
    ]
    return {"thread_id": item.get("id"), "messages": messages}


def _modify(
    session: Session, kind: str, item_id: str, add: Sequence[str], remove: Sequence[str]
) -> dict:
    body = {"addLabelIds": list(add), "removeLabelIds": list(remove)}
    return _changed(kind, session.request("POST", f"/{kind}/{item_id}/modify", json=body))


def add_labels(session: Session, kind: str, item_id: str, label_ids: Sequence[str]) -> dict:
    return _modify(session, kind, _id(item_id), _label_ids(label_ids), ())


def remove_labels(session: Session, kind: str, item_id: str, label_ids: Sequence[str]) -> dict:
    return _modify(session, kind, _id(item_id), (), _label_ids(label_ids))


def trash(session: Session, kind: str, item_id: str) -> dict:
    return _changed(kind, session.request("POST", f"/{kind}/{_id(item_id)}/trash"))


def untrash(session: Session, kind: str, item_id: str) -> dict:
    return _changed(kind, session.request("POST", f"/{kind}/{_id(item_id)}/untrash"))


def mark_spam(session: Session, kind: str, item_id: str) -> dict:
    return _modify(session, kind, _id(item_id), ("SPAM",), ("INBOX",))


def unmark_spam(session: Session, kind: str, item_id: str) -> dict:
    return _modify(session, kind, _id(item_id), ("INBOX",), ("SPAM",))


def _label_name(name: str) -> str:
    cleaned = name.strip() if isinstance(name, str) else ""
    if not cleaned or len(cleaned) > MAX_LABEL_NAME_CHARS or not cleaned.isprintable():
        raise GmailError(
            f"a label name is 1 to {MAX_LABEL_NAME_CHARS} printable characters on one line"
        )
    return cleaned


def _label(label: dict) -> dict:
    return {"id": label.get("id"), "name": label.get("name"), "type": label.get("type")}


def _user_label(session: Session, label_id: str) -> dict:
    """The label, once Gmail confirms the owner made it. System labels are never changed."""
    label = session.request("GET", f"/labels/{_id(label_id)}")
    if label.get("type") != "user":
        raise GmailError(f"{label_id} is a system label: it can't be renamed or deleted")
    return label


def create_label(session: Session, name: str) -> dict:
    body = {
        "name": _label_name(name),
        "labelListVisibility": "labelShow",
        "messageListVisibility": "show",
    }
    return {"label": _label(session.request("POST", "/labels", json=body))}


def rename_label(session: Session, label_id: str, name: str) -> dict:
    new_name = _label_name(name)
    old = _user_label(session, label_id)
    renamed = session.request("PATCH", f"/labels/{_id(label_id)}", json={"name": new_name})
    return {"label": _label(renamed), "previous_name": old.get("name")}


def delete_label(session: Session, label_id: str) -> dict:
    """Permanent: Gmail also takes the label off every message that had it."""
    old = _user_label(session, label_id)
    session.request("DELETE", f"/labels/{_id(label_id)}")
    return {"deleted_label": {"id": old.get("id"), "name": old.get("name")}, "permanent": True}


def update_draft(
    session: Session,
    draft_id: str,
    to: Sequence[str],
    subject: str,
    body: str,
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
) -> dict:
    """Replace a draft's recipients, subject and body with a plain-text message from this
    mailbox's address. It stays in its thread, with the headers that make it a reply; an
    empty subject keeps the one it had.

    The rebuilt message can't carry an attachment, an inline part, a Reply-To or another
    From address, so a draft with any of them is refused, not stripped. Formatting in the old
    body is lost.
    """
    path = f"/drafts/{_id(draft_id)}"
    old = session.request("GET", path, params={"format": "full"}).get("message", {})
    payload = old.get("payload", {})
    headers = mime.headers_of(payload)
    if not mime.is_text_only(payload):
        raise GmailError(
            "this draft has an attachment or an inline part, which an update would drop: edit "
            "it in Gmail"
        )
    if "reply-to" in headers:
        raise GmailError("this draft has a Reply-To, which an update would drop: edit it in Gmail")
    if "from" in headers:
        senders = email.utils.getaddresses([_unfold(headers["from"]) or ""])
        if [address.casefold() for _, address in senders] != [session.address.casefold()]:
            raise GmailError(
                "this draft's From isn't this mailbox's address alone, and an update would "
                "replace it: edit it in Gmail"
            )
    subject = subject or _unfold(headers.get("subject")) or ""
    raw = mime.build_raw_message(
        session.address,
        to,
        subject,
        body,
        cc,
        bcc,
        _unfold(headers.get("in-reply-to")),
        _unfold(headers.get("references")),
    )
    thread_id = old.get("threadId")
    message = {"raw": raw, **({"threadId": thread_id} if thread_id else {})}
    draft = session.request("PUT", path, json={"message": message})
    return {
        "draft_id": draft.get("id"),
        "message_id": draft.get("message", {}).get("id"),
        "thread_id": draft.get("message", {}).get("threadId"),
        "from": session.address,
        "to": list(to),
        "subject": subject,
    }


def delete_draft(session: Session, draft_id: str) -> dict:
    """Permanent: Gmail doesn't move a deleted draft to Trash."""
    session.request("DELETE", f"/drafts/{_id(draft_id)}")
    return {"deleted_draft_id": draft_id, "permanent": True}
