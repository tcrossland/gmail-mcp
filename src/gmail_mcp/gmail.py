"""The Gmail REST calls this server makes, and the shaping of their results.

The first part reads mail and creates drafts, and is all a mailbox gets by default. The calls
under "Changing mail" label, trash, mark spam, manage labels and edit drafts; the server
offers them only for a mailbox signed in with --manage. The calls under "Sending mail" send,
reply and forward; the server offers them only for a mailbox signed in with --send. There is
deliberately no call that deletes a received or sent message: the only deletes are of a draft
and of a label.
"""

import base64
import email.utils
import logging
import re
import threading
import time
import unicodedata
import urllib.parse
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace

import httpx2

from . import mime, oauth

log = logging.getLogger(__name__)

API = "https://gmail.googleapis.com/gmail/v1/users/me"
SUMMARY_HEADERS = ("From", "Reply-To", "To", "Cc", "Subject", "Date")


def _parts_mask(depth: int) -> str:
    mask = "partId,filename"
    for _ in range(depth):
        mask = f"partId,filename,parts({mask})"
    return mask


# What a summary is made from: a message's headers and the names of its files, and none of
# its content. Gmail's "metadata" format leaves the parts out, so this asks for the whole
# message and names the fields to send back. A mask can't pick headers by name, so every
# header comes back, not the six a summary shows. Nor can it follow parts to any depth, so
# it names them ten levels down: a file nested deeper, as in a forward of a forward of a
# forward, goes unlisted here, and the text format still lists it.
PARTS_DEPTH = 10
_SUMMARY_FIELDS = f"id,threadId,labelIds,snippet,payload(headers,{_parts_mask(PARTS_DEPTH)})"


def _summary_only(wrapper: str | None = None) -> dict:
    fields = f"id,{wrapper}({_SUMMARY_FIELDS})" if wrapper else _SUMMARY_FIELDS
    return {"format": "full", "fields": fields}


MESSAGE_SUMMARY, THREAD_SUMMARIES, DRAFT_SUMMARY = (
    _summary_only(),
    _summary_only("messages"),
    _summary_only("message"),
)
MAX_RESULTS_CAP = 50
# A thread's bodies together. Past this, older messages come back cut short or empty, each
# marked truncated; `get_message` still reads one of them up to its own limit.
MAX_THREAD_CHARS = 100_000
# Requests in flight at once when a listing's entries are fetched one by one.
FETCH_WORKERS = 8
# Gmail message, thread and draft ids: letters, digits, hyphen, underscore. Checked before an id
# goes into a URL path, so an argument can't walk the path to another endpoint or user.
ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
HEX = re.compile(r"[0-9a-f]{1,16}")
# What this server accepts as a page token: visible ASCII, no spaces. Its own limit, since Gmail
# doesn't describe its tokens.
PAGE_TOKEN = re.compile(r"[!-~]{1,2048}")
# Gmail's limit on label ids in one modify request.
MAX_LABELS_PER_CHANGE = 100
# Gmail's limit on a label's name.
MAX_LABEL_NAME_CHARS = 225
# Labels with their own calls, so a label change can't trash mail or mark it spam by accident.
OWN_TOOL_LABELS = frozenset({"TRASH", "SPAM"})
# The largest message `forward` will send on, as stored by Gmail. Larger ones are left to
# Gmail itself: the whole message is held in memory, and sent as one JSON request.
MAX_FORWARD_BYTES = 10_000_000
# The most files one call attaches to new mail. Together they keep to MAX_FORWARD_BYTES.
MAX_NEW_ATTACHMENTS = 20
# The longest name most file systems take; it also bounds the checks made on a name.
MAX_FILE_NAME_CHARS = 255
# The timeout on the read of the From header Gmail wrote, after a draft is made or mail sent.
# It bounds connecting and reading separately, so the whole read can take a little longer.
# See `_from_written`.
FROM_READ_SECONDS = 5.0
# The largest attachment `download_attachment` returns, and the most text of one. The file
# goes back in the tool's answer, so it is held in memory and read by the model.
MAX_ATTACHMENT_BYTES = 12_000_000
MAX_ATTACHMENT_CHARS = 100_000
PART_ID = re.compile(r"[0-9]{1,4}(\.[0-9]{1,4}){0,9}")
# Longer than other ids: Gmail's attachment ids run to hundreds of characters.
ATTACHMENT_ID = re.compile(r"[A-Za-z0-9_-]{1,4096}")
TEXT_TYPES = frozenset({"application/json", "application/xml"})
THREADS, MESSAGES = "threads", "messages"


# A request Gmail refuses as too many (429) is tried again, unless it sends: nothing from
# Google says a refused send never went, and mail can't be recalled. A server error (5xx) is
# tried again only for a GET: a change that failed that way may have been made.
RETRY_WAITS = (1.0, 2.0)  # seconds before the second and third tries
MAX_RETRY_AFTER = 8.0  # the longest wait Google's Retry-After header can ask for
TOO_MANY = 429
SERVER_ERRORS = frozenset({500, 502, 503, 504})
SEND_PATHS = frozenset({"/messages/send", "/drafts/send"})  # never tried again
# Gmail answers these with no body at all when there is nothing to list (seen 2026-12-12
# for a mailbox with no filters).
EMPTY_WHEN_NONE = frozenset({"/settings/filters"})


class GmailError(Exception):
    """A Gmail API call failed; the message carries Google's reason."""


def _retry_wait(response: httpx2.Response, tries_made: int) -> float:
    """Seconds to wait before trying again: Google's Retry-After when it gives a number of
    seconds, capped, else this try's own wait."""
    asked = response.headers.get("Retry-After", "").strip()
    if asked.isascii() and asked.isdigit():
        return min(float(asked), MAX_RETRY_AFTER)
    return RETRY_WAITS[tries_made - 1]


@dataclass
class Session:
    """One mailbox's credentials and a cached access token. Thread-safe."""

    alias: str
    address: str
    client: oauth.Client
    refresh_token: str = field(repr=False)
    http: httpx2.Client
    clock: Callable[[], float] = oauth.wall_clock
    sleep: Callable[[float], None] = time.sleep  # the wait between tries; tests replace it
    _token: oauth.AccessToken | None = field(default=None, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def access_token(self) -> str:
        with self._lock:
            now = self.clock()
            token = self._token
            if token is None or not oauth.is_fresh(token, now):
                token = self._token = oauth.refresh_access_token(
                    self.http, self.client, self.refresh_token, now
                )
            return token.token

    def granted_scope(self) -> str:
        """The scopes Google reports for this mailbox's grant, space-separated; empty if it
        reported none."""
        self.access_token()
        with self._lock:
            return self._token.scope if self._token else ""

    def request(self, method: str, path: str, *, once: bool = False, **kwargs) -> dict:
        """One call to Gmail's API, tried again as RETRY_WAITS says unless `once` is set."""
        waits = () if once else RETRY_WAITS
        for tries_made in range(1, len(waits) + 2):
            headers = {"Authorization": f"Bearer {self.access_token()}"}
            response = self.http.request(method, f"{API}{path}", headers=headers, **kwargs)
            status = response.status_code
            again = (status == TOO_MANY and path not in SEND_PATHS) or (
                method == "GET" and status in SERVER_ERRORS
            )
            if not again or tries_made > len(waits):
                break
            self.sleep(_retry_wait(response, tries_made))
        if response.status_code >= 400:
            try:
                reason = response.json()["error"]["message"]
            except ValueError, KeyError, TypeError:
                reason = f"HTTP {response.status_code}"
            raise GmailError(reason)
        if not response.content and (method == "DELETE" or path in EMPTY_WHEN_NONE):
            return {}  # a delete answers with no body, and so does an empty filter list
        try:
            return response.json()
        except ValueError:
            raise GmailError("Gmail returned a response that isn't JSON") from None


def _id(value: object) -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise GmailError(f"not a Gmail id: {value!r}")
    return value


def _unfold(value: str | None) -> str | None:
    """A header value from Gmail on one line, as a new header needs it."""
    return " ".join(value.split()) if value else value


def _cap(n: int) -> int:
    return max(1, min(n, MAX_RESULTS_CAP))


@dataclass(frozen=True)
class Page:
    """One page of a listing, and the token that asks Gmail for the page after it."""

    items: list[dict]
    next_page_token: str = ""  # empty on the last page


def _page(token: str | None) -> dict:
    """The query parameter for a page token Gmail handed back earlier; none for a first page.

    Gmail doesn't say what a token looks like, so this only refuses what can't be one."""
    if token is None:
        return {}
    if not isinstance(token, str) or not PAGE_TOKEN.fullmatch(token):
        raise GmailError("not a page token: use next_page_token from the page before")
    return {"pageToken": token}


def _next(listing: dict) -> str:
    token = listing.get("nextPageToken")
    return token if isinstance(token, str) else ""


GMAIL_WEB = "https://mail.google.com/mail/"


def _view_url(address: str, item: dict) -> str:
    """Where Gmail shows a result: its thread, or for a draft the draft open for editing.

    The draft form is the one Gmail's own links use: the thread id as a decimal number, then
    the draft's id. Empty when the ids aren't ids, so nothing else can get into a link.
    """
    thread_id, draft_id = item.get("thread_id"), item.get("draft_id")
    if not isinstance(thread_id, str) or not ID.fullmatch(thread_id):
        return ""
    mailbox = f"{GMAIL_WEB}?authuser={urllib.parse.quote(address, safe='@')}"
    # A draft that was sent is gone from Drafts: its result links to the thread.
    still_a_draft = isinstance(draft_id, str) and ID.fullmatch(draft_id) and not item.get("sent")
    if still_a_draft and HEX.fullmatch(thread_id):
        return f"{mailbox}#all?compose=thread-f:{int(thread_id, 16)}%2Bmsg-a:{draft_id}"
    return f"{mailbox}#all/{thread_id}"


def linked(address: str, value):
    """`value` with a `view_url` on each result in it that names a thread or a draft. A
    result's own contents get none: the messages of a thread share the thread's link."""
    if isinstance(value, list):
        return [linked(address, item) for item in value]
    if not isinstance(value, dict):
        return value
    if "thread_id" in value:
        url = _view_url(address, value)
        return {**value, "view_url": url} if url else value
    return {key: linked(address, item) for key, item in value.items()}


def message_summary(message: dict) -> dict:
    headers = mime.headers_of(message.get("payload", {}))
    return {
        "message_id": message.get("id"),
        "thread_id": message.get("threadId"),
        "labels": message.get("labelIds", []),
        "snippet": message.get("snippet", ""),
        **{
            name.lower().replace("-", "_"): headers.get(name.lower(), "")
            for name in SUMMARY_HEADERS
        },
    }


def message_listed(message: dict) -> dict:
    """A summary with the names of the message's files, for an answer that carries no body."""
    files = mime.attachment_parts(message.get("payload", {}))
    return {**message_summary(message), "attachments": [part["filename"] for part in files]}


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


def _fetch_each(session: Session, paths: list[str], params: dict) -> list[dict]:
    """What `params` asks for of each path, in order, a few requests at a time."""
    if not paths:
        return []
    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        return list(pool.map(lambda path: session.request("GET", path, params=params), paths))


def get_profile(session: Session) -> dict:
    return session.request("GET", "/profile")


MAX_MESSAGES_PER_THREAD = 5


def _thread_listed(thread_id: str, messages: Sequence[dict], count: int) -> dict:
    """One search result: the thread's latest message, and with `count` above 1 up to
    `count` - 1 messages before it, newest first."""
    listed = {
        "thread_id": thread_id,
        "message_count": len(messages),
        "latest": message_listed(messages[-1]) if messages else {},
    }
    if count > 1:
        listed["earlier"] = [message_listed(m) for m in reversed(messages[-count:-1])]
    return listed


def search_threads(
    session: Session,
    query: str,
    max_results: int,
    page_token: str | None = None,
    *,
    messages_per_thread: int = 1,
) -> Page:
    if not 1 <= messages_per_thread <= MAX_MESSAGES_PER_THREAD:
        raise GmailError(f"messages_per_thread is from 1 to {MAX_MESSAGES_PER_THREAD}")
    listing = session.request(
        "GET",
        "/threads",
        params={"q": query, "maxResults": _cap(max_results)} | _page(page_token),
    )
    ids = [_id(item["id"]) for item in listing.get("threads", [])]
    threads = _fetch_each(session, [f"/threads/{i}" for i in ids], THREAD_SUMMARIES)
    results = [
        _thread_listed(thread_id, thread.get("messages", []), messages_per_thread)
        for thread_id, thread in zip(ids, threads, strict=True)
    ]
    return Page(results, _next(listing))


def _form(value: str, allowed: Sequence[str]) -> str:
    if value not in allowed:
        raise GmailError(f"format is one of {', '.join(allowed)}")
    return value


def get_thread(session: Session, thread_id: str, form: str = "text") -> dict:
    """Every message of a thread: with its text, or as "headers", which fetches no body."""
    bare = _form(form, ("text", "headers")) == "headers"
    params = THREAD_SUMMARIES if bare else {"format": "full"}
    thread = session.request("GET", f"/threads/{_id(thread_id)}", params=params)
    messages = thread.get("messages", [])
    return {
        "thread_id": thread.get("id"),
        "messages": [message_listed(m) for m in messages] if bare else thread_messages(messages),
    }


def get_message(session: Session, message_id: str, form: str = "text") -> dict:
    """One message: with its text, with its "html" as it came, or as "headers", which
    fetches no body."""
    form = _form(form, ("text", "html", "headers"))
    path = f"/messages/{_id(message_id)}"
    if form == "headers":
        return message_listed(session.request("GET", path, params=MESSAGE_SUMMARY))
    message = session.request("GET", path, params={"format": "full"})
    if form == "html":
        return {**message_summary(message), "body": mime.body_html(message.get("payload", {}))}
    return message_full(message)


@dataclass(frozen=True)
class Download:
    """An attachment: what it is, and either its text or its bytes."""

    about: dict
    text: str | None = None
    truncated: bool = False
    data: bytes | None = None


def _decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _attachment_part(
    session: Session, message_id: object, part_id: object
) -> tuple[dict, str, bytes]:
    """An attachment's part as Gmail lists it, its content as Gmail encodes it, and its bytes.

    One over MAX_ATTACHMENT_BYTES is refused, before fetching it when Gmail gives its size.
    """
    if not isinstance(part_id, str) or not PART_ID.fullmatch(part_id):
        raise GmailError(f"not a part id: {part_id!r}")
    message = session.request("GET", f"/messages/{_id(message_id)}", params={"format": "full"})
    parts = mime.attachment_parts(message.get("payload", {}))
    part = next((p for p in parts if p.get("partId") == part_id), None)
    if part is None:
        listed = ", ".join(f"{p.get('partId')} ({p['filename']})" for p in parts) or "none"
        raise GmailError(f"no attachment with part id {part_id} in this message; it has: {listed}")
    name, body = part["filename"], part.get("body", {})

    def too_large(size: int) -> GmailError:
        limit = MAX_ATTACHMENT_BYTES // 1_000_000
        return GmailError(
            f"{name} is too large to download here ({size // 1_000_000} MB; the limit is "
            f"{limit} MB): open it in Gmail"
        )

    if (body.get("size") or 0) > MAX_ATTACHMENT_BYTES:
        raise too_large(body["size"])
    encoded = body.get("data")
    if encoded is None:
        attachment_id = body.get("attachmentId")
        if not isinstance(attachment_id, str) or not ATTACHMENT_ID.fullmatch(attachment_id):
            raise GmailError("not a Gmail id: this attachment's id")
        path = f"/messages/{message_id}/attachments/{attachment_id}"
        encoded = session.request("GET", path).get("data") or ""
    data = _decode(encoded)
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise too_large(len(data))
    if not data and body.get("size"):
        raise GmailError(f"Gmail returned nothing for {name}: open it in Gmail")
    return part, encoded, data


def get_attachment(session: Session, message_id: str, part_id: str) -> Download:
    """One attachment of a message, by the part id that reading the message lists for it.

    A text file comes back as text, cut at MAX_ATTACHMENT_CHARS; anything else as its bytes.
    """
    part, encoded, data = _attachment_part(session, message_id, part_id)
    kind = part.get("mimeType") or "application/octet-stream"
    about = {
        "message_id": message_id,
        "part_id": part_id,
        "filename": part["filename"],
        "mime_type": kind,
        "size": len(data),
    }
    if kind.startswith("text/") or kind in TEXT_TYPES:
        text = mime.decode_text(part, encoded)
        return Download(about, text[:MAX_ATTACHMENT_CHARS], len(text) > MAX_ATTACHMENT_CHARS)
    return Download(about, data=data)


ATTACHMENT_KEYS = frozenset({"filename", "mime_type", "content", "message_id", "part_id", "inline"})


def _new_attachment(session: Session, spec: dict) -> mime.Attachment:
    """One file to attach: from base64 `content` with a `filename`, or fetched from a message
    in this mailbox by `message_id` and `part_id`."""
    if not isinstance(spec, dict) or set(spec) - ATTACHMENT_KEYS:
        raise GmailError(f"an attachment takes only {', '.join(sorted(ATTACHMENT_KEYS))}")
    content, message_id, part_id = spec.get("content"), spec.get("message_id"), spec.get("part_id")
    if (content is None) == (message_id is None) or (content is not None and part_id is not None):
        raise GmailError("give each attachment either content, or message_id and part_id")
    charset = None
    if content is None:
        part, _, data = _attachment_part(session, message_id, part_id)
        name = spec.get("filename") or part["filename"]
        kind = spec.get("mime_type") or part.get("mimeType") or ""
        charset = mime.part_charset(part)
    else:
        name, kind = spec.get("filename"), spec.get("mime_type") or ""
        if not isinstance(content, str) or content.startswith("sha256:"):
            raise GmailError("an attachment's content must be the file itself, in base64")
        try:  # line breaks and spaces are allowed, as in base64 written out by a tool
            data = base64.b64decode("".join(content.split()), validate=True)
        except ValueError:
            raise GmailError(
                "an attachment's content isn't base64: use the standard alphabet, with padding"
            ) from None
        if not data:
            raise GmailError("an attachment's content is empty")
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        raise GmailError("an attachment with content needs a filename")
    if len(name) > MAX_FILE_NAME_CHARS:
        raise GmailError(
            f"an attachment's name can't be over {MAX_FILE_NAME_CHARS} characters: give "
            "another in filename"
        )
    if not mime.usable_file_name(name):
        raise GmailError(
            "an attachment's name can't hold control characters or direction marks: give "
            "another in filename"
        )
    if mime.holds_encoded_word(name):
        raise GmailError(
            "an attachment's name can't hold an encoded word (=?...?=), which a mail program "
            "may show as another name: give another in filename"
        )
    kind = kind.lower() if isinstance(kind, str) else ""
    if not mime.MIME_TYPE.fullmatch(kind) or kind.startswith(("multipart/", "message/")):
        kind = "application/octet-stream"  # a type that can't be written as one file
    return mime.Attachment(name, kind, data, charset if kind.startswith("text/") else None)


@dataclass(frozen=True)
class Attached:
    """What a call asks to attach: files to download, and pictures its HTML shows inside the
    text. A picture's Content-ID is `attN`, N its place among all the attachments, as
    Claude's built-in Gmail connector has it."""

    files: tuple[mime.Attachment, ...] = ()
    pictures: tuple[mime.Inline, ...] = ()

    @property
    def everything(self) -> tuple[mime.Attachment, ...]:
        return (*self.files, *(picture.file for picture in self.pictures))


def _check_shown(specs: Sequence[dict], html_body: str | None) -> list[bool]:
    """Which attachments are inline. Refuse one that `html_body` doesn't show as cid:attN,
    before any file is fetched."""
    inline = [spec.get("inline", False) if isinstance(spec, dict) else False for spec in specs]
    for index, wanted in enumerate(inline):
        if not isinstance(wanted, bool):
            raise GmailError("an attachment's inline is true or false")
        if not wanted:
            continue
        if not html_body:
            raise GmailError(
                'an inline attachment needs html_body, which shows it as <img src="cid:attN">, '
                "N its place in attachments"
            )
        if not mime.shows_picture(html_body, f"att{index}"):
            raise GmailError(
                f'html_body doesn\'t show attachment {index}: add <img src="cid:att{index}"> '
                "to it, or leave inline out"
            )
    return inline


def _attached(session: Session, specs: Sequence[dict], html_body: str | None) -> Attached:
    """The files a call asks to attach, within the limits a forward has. `html_body` is the
    caller's own, before a signature or a quote is added: only it can show a new picture."""
    if len(specs) > MAX_NEW_ATTACHMENTS:
        raise GmailError(f"a message takes at most {MAX_NEW_ATTACHMENTS} attachments")
    shown = _check_shown(specs, html_body)
    files: list[mime.Attachment] = []
    pictures: list[mime.Inline] = []
    total = 0
    for index, (spec, inline) in enumerate(zip(specs, shown, strict=True)):
        file = _new_attachment(session, spec)
        if inline:
            pictures.append(mime.Inline(f"att{index}", file))
        else:
            files.append(file)
        total += len(file.data)
        if total > MAX_FORWARD_BYTES:
            limit = MAX_FORWARD_BYTES // 1_000_000
            raise GmailError(f"the attachments are over {limit} MB together: send them from Gmail")
    return Attached(tuple(files), tuple(pictures))


def check_pictures(pictures: Sequence[mime.Inline], quoted: Sequence[mime.Inline] = ()) -> None:
    """Refuse an inline picture that isn't a picture, or that has the Content-ID of one in
    the quoted original."""
    taken = {picture.content_id.casefold() for picture in quoted}
    for picture in pictures:
        place = picture.content_id.removeprefix("att")
        if not picture.file.mime_type.startswith("image/"):
            raise GmailError(
                f"attachment {place} is inline but isn't a picture: give its mime_type, such "
                "as image/png, or leave inline out"
            )
        if picture.content_id.casefold() in taken:
            raise GmailError(
                f"the quoted original already has a picture called {picture.content_id}: "
                "reply with quote_original false, or attach it as a file"
            )


def _pictured(inline: Sequence[mime.Inline]) -> list[str]:
    """The names of the pictures a message shows inside its text."""
    return [picture.file.filename or "(no name)" for picture in inline]


def _named(files: Sequence[mime.Attachment]) -> dict:
    return {"attachments": [file.filename for file in files]} if files else {}


def list_filters(session: Session) -> list[dict]:
    """The mailbox's filters: each one's id, Gmail's criteria as they are, and its actions,
    with label ids named. Needs only gmail.readonly."""
    found = session.request("GET", "/settings/filters").get("filter") or []
    filters = [entry for entry in found if isinstance(entry, dict) and entry.get("id")]
    if not filters:
        return []
    names = {label["id"]: label.get("name") or label["id"] for label in list_labels(session)}
    return [_filter_shown(entry, names) for entry in filters]


def _filter_shown(entry: dict, names: dict[str, str]) -> dict:
    """One filter as the tools give it: label ids named where `names` knows them."""

    def named(ids: object) -> list[str]:
        return [names.get(i, i) for i in ids if isinstance(i, str)] if isinstance(ids, list) else []

    action = entry.get("action") or {}
    return {
        "filter_id": entry.get("id"),
        "criteria": entry.get("criteria") or {},
        "add_labels": named(action.get("addLabelIds")),
        "remove_labels": named(action.get("removeLabelIds")),
        **({"forward_to": action["forward"]} if action.get("forward") else {}),
    }


def _label_names(session: Session) -> dict[str, str]:
    """Label ids to names, for an answer about a change already made: a failed read gives
    no names rather than failing the call, and is tried once."""
    try:
        found = session.request("GET", "/labels", once=True, timeout=FROM_READ_SECONDS)
    except Exception as error:  # the change is made whatever this read does
        log.warning("[%s] couldn't read label names (%s): answering with ids", session.alias, error)
        return {}
    labels = found.get("labels") or []
    return {
        label["id"]: label.get("name") or label["id"]
        for label in labels
        if isinstance(label, dict) and isinstance(label.get("id"), str)
    }


# Making and deleting filters. Offered only for a mailbox signed in with --filters (ADR 0009).
# A filter can't forward, trash or mark spam: those aren't arguments here, so no call can ask.

MAX_FILTER_TEXT = 1_000  # characters in one criterion; Gmail's own limit isn't documented


@dataclass(frozen=True)
class FilterCriteria:
    """Which arriving mail a filter acts on, in Gmail's own terms."""

    sender: str = ""
    to: str = ""
    subject: str = ""
    query: str = ""
    negated_query: str = ""
    has_attachment: bool = False
    exclude_chats: bool = False
    larger_than: int | None = None  # bytes
    smaller_than: int | None = None


@dataclass(frozen=True)
class FilterActions:
    """What a filter does to that mail: only what can be undone from the mail itself."""

    add_label_id: str = ""  # one of the owner's own labels
    star: bool = False
    mark_important: bool = False
    never_important: bool = False
    skip_inbox: bool = False
    mark_read: bool = False
    never_spam: bool = False


def filter_body(criteria: FilterCriteria, actions: FilterActions) -> dict:
    """The body of Gmail's filters.create for these criteria and actions, or a GmailError
    saying what is wrong. Checks only what is given; the label is checked against Gmail."""
    found: dict = {}
    for key, value in (
        ("from", criteria.sender),
        ("to", criteria.to),
        ("subject", criteria.subject),
        ("query", criteria.query),
        ("negatedQuery", criteria.negated_query),
    ):
        text = value.strip()
        if len(text) > MAX_FILTER_TEXT:
            raise GmailError(f"a filter's {key} can't be over {MAX_FILTER_TEXT} characters")
        if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in text):
            raise GmailError(f"a filter's {key} can't hold line breaks or control characters")
        if text:
            found[key] = text
    if criteria.has_attachment:
        found["hasAttachment"] = True
    if criteria.exclude_chats:
        found["excludeChats"] = True
    if criteria.larger_than is not None and criteria.smaller_than is not None:
        raise GmailError("give larger_than or smaller_than, not both: Gmail takes one size")
    for comparison, size in (("larger", criteria.larger_than), ("smaller", criteria.smaller_than)):
        if size is not None:
            if size < 1:
                raise GmailError(f"{comparison}_than is a number of bytes above 0")
            found |= {"size": size, "sizeComparison": comparison}
    if not set(found) - {"excludeChats"}:
        raise GmailError("a filter needs at least one criterion, such as sender or query")
    if actions.mark_important and actions.never_important:
        raise GmailError("give mark_important or never_important, not both")
    add = [
        *([_id(actions.add_label_id)] if actions.add_label_id else []),
        *(["STARRED"] if actions.star else []),
        *(["IMPORTANT"] if actions.mark_important else []),
    ]
    remove = [
        *(["INBOX"] if actions.skip_inbox else []),
        *(["UNREAD"] if actions.mark_read else []),
        *(["IMPORTANT"] if actions.never_important else []),
        *(["SPAM"] if actions.never_spam else []),
    ]
    if not add and not remove:
        raise GmailError("a filter needs at least one action, such as add_label_id or skip_inbox")
    action = {
        **({"addLabelIds": add} if add else {}),
        **({"removeLabelIds": remove} if remove else {}),
    }
    return {"criteria": found, "action": action}


def create_filter(session: Session, criteria: FilterCriteria, actions: FilterActions) -> dict:
    """Make a filter, which acts on every message that arrives from now on. Its label must be
    one the owner made: a system label such as TRASH or SPAM is refused before Gmail is
    asked."""
    body = filter_body(criteria, actions)  # before any request
    if actions.add_label_id:
        _user_label(session, actions.add_label_id, "added by a filter")
    made = session.request("POST", "/settings/filters", json=body)
    if not made.get("id"):
        raise GmailError("Gmail didn't say which filter it made: check list_filters")
    # The filter is made by now: naming its labels must not fail the call.
    return {"created_filter": _filter_shown({**body, **made}, _label_names(session))}


def delete_filter(session: Session, filter_id: str) -> dict:
    """Permanent. The filter stops acting on new mail; mail it already acted on stays as it
    is. The answer gives the whole filter, the only record left of one the owner made in
    Gmail, which may do what create_filter can't."""
    path = f"/settings/filters/{_id(filter_id)}"
    old = session.request("GET", path)
    session.request("DELETE", path)
    shown = _filter_shown({**old, "id": old.get("id") or filter_id}, _label_names(session))
    return {"deleted_filter": shown, "permanent": True}


def list_labels(session: Session) -> list[dict]:
    labels = session.request("GET", "/labels").get("labels", [])
    return [{"id": lab["id"], "name": lab["name"], "type": lab.get("type")} for lab in labels]


@dataclass(frozen=True)
class RepliedTo:
    """What a reply takes from the message it answers."""

    thread_id: str | None = None
    in_reply_to: str | None = None
    references: str | None = None
    subject: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    size: int = 0


REPLY_HEADERS = ("Message-ID", "References", "Subject", "From", "Reply-To", "To", "Cc")


def _replied_to(session: Session, message_id: str) -> RepliedTo:
    original = session.request(
        "GET",
        f"/messages/{_id(message_id)}",
        params={"format": "metadata", "metadataHeaders": list(REPLY_HEADERS)},
    )
    headers = {
        name: _unfold(value) or ""
        for name, value in mime.headers_of(original.get("payload", {})).items()
    }
    in_reply_to = headers.get("message-id") or None
    return RepliedTo(
        thread_id=original.get("threadId"),
        in_reply_to=in_reply_to,
        references=" ".join(filter(None, [headers.get("references"), in_reply_to])) or None,
        subject=headers.get("subject", ""),
        headers=headers,
        size=original.get("sizeEstimate") or 0,
    )


def _in_thread(raw: str, thread_id: str | None) -> dict:
    return {"raw": raw, **({"threadId": thread_id} if thread_id else {})}


# The addresses a mailbox sends from: its own, and those its owner has added under "Send mail
# as" in Gmail and verified. See ADR 0007.

# An address alone, with no name, brackets or list: all `from_address` takes.
PLAIN_ADDRESS = re.compile(r"[^\s<>\"(),;:@]+@[^\s<>\"(),;:@]+")


@dataclass(frozen=True)
class Sender:
    """One "Send mail as" entry, as Gmail's settings hold it."""

    address: str
    name: str = ""
    reply_to: str = ""
    signature: str = ""
    default: bool = False  # the one Gmail writes on mail that has no From
    primary: bool = False  # the mailbox's own address
    usable: bool = True  # the primary, or one whose owner has verified it


def _entry(entry: dict, own: str) -> Sender:
    address = str(entry.get("sendAsEmail") or "")
    primary = bool(entry.get("isPrimary")) or address.casefold() == own.casefold()
    found = entry.get("signature")
    return Sender(
        address=address,
        name=str(entry.get("displayName") or ""),
        reply_to=str(entry.get("replyToAddress") or ""),
        signature=found if isinstance(found, str) and mime.has_content(found) else "",
        default=bool(entry.get("isDefault")),
        primary=primary,
        # The primary's entry has no verification status at all.
        usable=primary or entry.get("verificationStatus") == "accepted",
    )


def settled(found: Sequence[Sender], own: str) -> tuple[Sender, ...]:
    """The entries with the primary among them and exactly one default: the usable entry
    Gmail marks, else the primary."""
    if not any(entry.primary for entry in found):
        found = (Sender(address=own, primary=True), *found)
    marked = next((entry for entry in found if entry.default and entry.usable), None)
    chosen = marked or next(entry for entry in found if entry.primary)
    return tuple(replace(entry, default=entry is chosen) for entry in found)


def senders(session: Session) -> tuple[Sender, ...]:
    """The mailbox's "Send mail as" entries, read from Gmail now: nothing is kept between
    calls, so an address its owner removes stops being usable at once."""
    listing = session.request("GET", "/settings/sendAs")
    entries = [e for e in listing.get("sendAs") or [] if isinstance(e, dict)]
    found = [_entry(entry, session.address) for entry in entries if entry.get("sendAsEmail")]
    return settled(found, session.address)


def check_from_address(from_address: str | None) -> None:
    """Refuse a `from_address` that is more than an address, before anything is fetched. A
    name beside it would be sent as written, and Gmail would keep it."""
    if from_address is None:
        return
    given = from_address.strip()
    # The address is only ever compared with the ones Gmail lists, so a character that
    # doesn't print could only fail to match, and would then be shown in the refusal, where a
    # direction mark can disguise the address.
    if not PLAIN_ADDRESS.fullmatch(given) or not given.isprintable():
        raise GmailError(
            "from_address takes an address alone, such as name@example.com: the name that "
            "goes with it comes from Gmail's settings"
        )


def sender_for(entries: Sequence[Sender], from_address: str | None) -> Sender:
    """The entry mail is sent from: the one `from_address` names, or the default. An address
    Gmail doesn't list, or lists as unverified, is refused: Gmail would not refuse it, it
    would send the mail from the primary address instead."""
    if from_address is None:
        return next(entry for entry in entries if entry.default)
    check_from_address(from_address)
    wanted = from_address.strip().casefold()
    found = next((entry for entry in entries if entry.address.casefold() == wanted), None)
    usable = ", ".join(entry.address for entry in entries if entry.usable)
    if found is None:
        raise GmailError(
            f"{from_address.strip()} isn't one of this mailbox's addresses. It can send from: "
            f"{usable}. Its owner adds one under 'Send mail as' in Gmail's settings"
        )
    if not found.usable:
        raise GmailError(
            f"{found.address} is awaiting verification in Gmail's settings, so Gmail won't "
            f"send from it yet. This mailbox can send from: {usable}"
        )
    return found


def _sender(session: Session, from_address: str | None) -> Sender:
    check_from_address(from_address)
    return sender_for(senders(session), from_address)


def _own(entries: Sequence[Sender]) -> frozenset[str]:
    """The addresses that are this mailbox's own, casefolded: the ones it can send from."""
    return frozenset(entry.address.casefold() for entry in entries if entry.usable)


def _listed(*values: str | None) -> list[str]:
    """The bare addresses in some address headers, casefolded."""
    found = email.utils.getaddresses([value for value in values if value])
    return [address.casefold() for _, address in found if "@" in address]


def reply_sender(
    entries: Sequence[Sender], headers: dict[str, str], from_address: str | None = None
) -> Sender:
    """The entry a reply is from: the one `from_address` names, else the address the original
    was sent to. A reply to mail the mailbox sent goes from the address that sent it. When
    the original names none of the mailbox's addresses, or more than one, it is the default.

    Gmail's own "reply from the same address" setting does nothing for mail made through its
    API, so the server chooses.
    """
    if from_address is not None:
        return sender_for(entries, from_address)
    own = _own(entries)
    written_by = set(_listed(headers.get("from")))
    sent_here = bool(written_by) and written_by <= own
    named = written_by if sent_here else set(_listed(headers.get("to"), headers.get("cc"))) & own
    if len(named) != 1:
        return sender_for(entries, None)
    (address,) = named
    return next(entry for entry in entries if entry.usable and entry.address.casefold() == address)


def draft_sender(entries: Sequence[Sender], headers: dict[str, str]) -> Sender | None:
    """The entry a stored draft is from, when its From is one of the mailbox's addresses and
    no other; None for any other From. A draft with no From is from the default."""
    if "from" not in headers:
        return sender_for(entries, None)
    written_by = _listed(_unfold(headers["from"]))
    if len(written_by) != 1 or written_by[0] not in _own(entries):
        return None
    return next(e for e in entries if e.usable and e.address.casefold() == written_by[0])


def _written_by(sender: Sender) -> dict:
    """What the message builder is told about the sender. The default address gets no From
    header: Gmail writes that one, with the name its own apps use."""
    return {
        "sender": None if sender.default else (sender.name, sender.address),
        "reply_to": sender.reply_to or None,
    }


def _signed(
    sender: Sender, body: str, html_body: str | None, include: bool
) -> tuple[str, str | None, dict]:
    """The body with the sending address's signature after it when `include` is set, and
    what the result should say about it. An address with no signature is left as it is, and
    said so."""
    if not include:
        return body, html_body, {}
    if not sender.signature:
        return body, html_body, {"signature_included": False}
    return *mime.signed(body, html_body, sender.signature), {"signature_included": True}


def _whole(session: Session, message_id: str) -> bytes:
    """The message as it was sent, every part included."""
    encoded = session.request("GET", f"/messages/{_id(message_id)}", params={"format": "raw"})
    padded = encoded.get("raw", "") + "=" * (-len(encoded.get("raw", "")) % 4)
    return base64.urlsafe_b64decode(padded)


@dataclass(frozen=True)
class Body:
    """What a message says: its text, its HTML version if it has one, and the pictures that
    HTML shows."""

    text: str
    html: str | None = None
    inline: tuple[mime.Inline, ...] = ()


def _too_large_to_quote(size: int) -> GmailError:
    limit = MAX_FORWARD_BYTES // 1_000_000
    return GmailError(
        f"this message is too large to quote ({size // 1_000_000} MB; the limit is {limit} "
        "MB): reply with quote_original false"
    )


def _quoting(
    session: Session, message_id: str, size: int, body: str, html_body: str | None
) -> Body:
    """The body of a reply with the original quoted after it. An original with an HTML
    version keeps it, with the pictures it shows; its attachments are not carried."""
    if size > MAX_FORWARD_BYTES:
        raise _too_large_to_quote(size)
    raw = _whole(session, message_id)
    if len(raw) > MAX_FORWARD_BYTES:
        raise _too_large_to_quote(len(raw))
    try:
        original = mime.read_original(raw)
    except ValueError as error:  # a header the parser refuses, such as a name with a line break
        raise GmailError(
            "this message can't be read to quote it: reply with quote_original false"
        ) from error
    return Body(
        mime.quoted_text(body or mime.html_to_text(html_body or ""), original),
        mime.quoted_html(html_body or mime.text_as_html(body), original),
        original.inline,
    )


def _within_limit(files: Sequence[mime.Attachment], said: Body) -> None:
    """Refuse a quoting reply whose files, with the text and pictures of the original it
    quotes, pass the limit either is held to alone."""
    size = (
        sum(len(file.data) for file in files)
        + sum(len(picture.file.data) for picture in said.inline)
        + len(said.text.encode())
        + len((said.html or "").encode())
    )
    if files and size > MAX_FORWARD_BYTES:
        limit = MAX_FORWARD_BYTES // 1_000_000
        raise GmailError(
            f"the attachments and the quoted original are over {limit} MB together: reply "
            "with quote_original false, or attach fewer files"
        )


def create_draft(
    session: Session,
    to: Sequence[str],
    subject: str,
    body: str,
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    reply_to_message_id: str | None = None,
    html_body: str | None = None,
    quote_original: bool = True,
    *,
    include_signature: bool = False,
    attachments: Sequence[dict] = (),
    from_address: str | None = None,
) -> dict:
    """Create a draft from the mailbox's default address, or the one `from_address` names;
    with a message id, as a reply in its thread, from the address that message was sent to,
    with that message quoted after the body unless `quote_original` is false."""
    if not to:
        raise mime.DraftError("a message needs at least one To address")  # before any fetch
    mime.check_envelope(to, cc, bcc, subject)
    check_from_address(from_address)
    original = _replied_to(session, reply_to_message_id) if reply_to_message_id else RepliedTo()
    sender = reply_sender(senders(session), original.headers, from_address)
    attached = _attached(session, attachments, html_body)
    check_pictures(attached.pictures)
    body, html_body, signed = _signed(sender, body, html_body, include_signature)
    said = Body(body, html_body)
    replying_quoted = bool(reply_to_message_id) and quote_original
    if reply_to_message_id:
        subject = subject or mime.reply_subject(original.subject)
        if quote_original:
            said = _quoting(session, reply_to_message_id, original.size, body, html_body)
            check_pictures(attached.pictures, said.inline)
            _within_limit(attached.everything, said)
    pictures = (*said.inline, *attached.pictures)
    raw = mime.build_raw_message(
        to,
        subject,
        said.text,
        cc,
        bcc,
        original.in_reply_to,
        original.references,
        said.html,
        attached.files,
        inline=pictures,
        **_written_by(sender),
    )
    message = _in_thread(raw, original.thread_id)
    draft = session.request("POST", "/drafts", json={"message": message})
    return {
        "draft_id": draft.get("id"),
        "message_id": draft.get("message", {}).get("id"),
        "thread_id": draft.get("message", {}).get("threadId"),
        **_from_written(session, draft.get("message", {}).get("id"), sender.address),
        "to": list(to),
        "subject": subject,
        **({"quoted_original": quote_original} if reply_to_message_id else {}),
        **({"inline_pictures": _pictured(pictures)} if replying_quoted or pictures else {}),
        **signed,
        **_named(attached.files),
    }


def list_drafts(
    session: Session, max_results: int, query: str = "", page_token: str | None = None
) -> Page:
    params = {"maxResults": _cap(max_results)} | ({"q": query} if query else {})
    listing = session.request("GET", "/drafts", params=params | _page(page_token))
    ids = [_id(item["id"]) for item in listing.get("drafts", [])]
    drafts = _fetch_each(session, [f"/drafts/{i}" for i in ids], DRAFT_SUMMARY)
    items = [
        {"draft_id": draft_id, **message_listed(draft.get("message", {}))}
        for draft_id, draft in zip(ids, drafts, strict=True)
    ]
    return Page(items, _next(listing))


def get_draft(session: Session, draft_id: str) -> dict:
    draft = session.request("GET", f"/drafts/{_id(draft_id)}", params={"format": "full"})
    return {"draft_id": draft.get("id"), **message_full(draft.get("message", {}))}


# Changing mail. Offered only for a mailbox signed in with --manage.


def _label_ids(values: Sequence[str], *, needed: bool = True) -> list[str]:
    ids = [_id(value) for value in values]
    if needed and not ids:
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


def update_labels(
    session: Session, kind: str, item_id: str, add: Sequence[str], remove: Sequence[str]
) -> dict:
    """Add some labels and remove others in one change."""
    adding, removing = _label_ids(add, needed=False), _label_ids(remove, needed=False)
    if not adding and not removing:
        raise GmailError("give at least one label id; list_labels shows them")
    both = sorted(set(adding) & set(removing))
    if both:
        raise GmailError(f"{', '.join(both)} is in both lists: add a label or remove it, not both")
    return _modify(session, kind, _id(item_id), adding, removing)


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


def _from_written(session: Session, message_id: object, expected: str) -> dict:
    """An answer's `from`: the sender Gmail wrote on a draft or message made here, the
    address it went from with the name that address's mail carries. `expected` is the
    address the server meant, which is the answer when the read fails, marked
    `from_unconfirmed`: Gmail writes the primary on mail from an address it no longer
    accepts, so the address meant may not be the one used.

    The mail is already stored or sent by the time this is read, so a failure here must not
    fail the call or hold its answer up: the read is tried once, briefly. A caller left
    waiting might take a send for failed and send again.
    """
    unconfirmed = {"from": expected, "from_unconfirmed": True}
    try:
        stored = session.request(
            "GET",
            f"/messages/{_id(message_id)}",
            once=True,
            timeout=FROM_READ_SECONDS,
            params={"format": "metadata", "metadataHeaders": ["From"]},
        )
        headers = mime.headers_of(stored.get("payload", {}))
        shown = mime.sender_shown(headers.get("from", ""))
        return {"from": shown} if shown else unconfirmed
    except Exception as error:  # whatever went wrong, the mail itself is made
        log.warning(
            "[%s] couldn't read the sender Gmail wrote (%s): answering with the address meant",
            session.alias,
            type(error).__name__,
        )
        return unconfirmed


def _label(label: dict) -> dict:
    return {"id": label.get("id"), "name": label.get("name"), "type": label.get("type")}


def _user_label(session: Session, label_id: str, use: str = "renamed or deleted") -> dict:
    """The label, once Gmail confirms the owner made it. System labels are never changed."""
    label = session.request("GET", f"/labels/{_id(label_id)}")
    if label.get("type") != "user":
        raise GmailError(f"{label_id} is a system label: it can't be {use}")
    return label


def create_label(session: Session, name: str) -> dict:
    body = {
        "name": _label_name(name),
        "labelListVisibility": "labelShow",
        "messageListVisibility": "show",
    }
    made = _label(session.request("POST", "/labels", json=body))
    # Gmail's answer to a create leaves the type out; a label made here is always the user's.
    return {"label": made | {"type": made["type"] or "user"}}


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
    html_body: str | None = None,
    *,
    include_signature: bool = False,
    from_address: str | None = None,
) -> dict:
    """Replace a draft's recipients, subject and body with a new message from the address the
    draft was from, or the one `from_address` names. It stays in its thread, with the
    headers that make it a reply; an empty subject keeps the one it had.

    The rebuilt message can't carry an attachment, an inline part, a Reply-To that isn't its
    address's own or a From that isn't one of the mailbox's addresses, so a draft with any of
    them is refused, not stripped. Formatting in the old body is lost.
    """
    check_from_address(from_address)
    path = f"/drafts/{_id(draft_id)}"
    old = session.request("GET", path, params={"format": "full"}).get("message", {})
    payload = old.get("payload", {})
    headers = mime.headers_of(payload)
    if not mime.is_text_only(payload):
        raise GmailError(
            "this draft has an attachment or an inline part, which an update would drop: edit "
            "it in Gmail"
        )
    subject = subject or _unfold(headers.get("subject")) or ""
    mime.check_envelope(to, cc, bcc, subject)  # before the addresses are read
    entries = senders(session)
    was_from = draft_sender(entries, headers)
    if was_from is None:
        raise GmailError(
            "this draft's From isn't one of this mailbox's addresses alone, and an update "
            "would replace it: edit it in Gmail"
        )
    # A Reply-To the server wrote for the draft's address is that address alone, and is
    # written again. Any other is the owner's own, and a rebuild would lose or change it:
    # one with a name beside it, a second address, or nothing the parser reads as an address.
    # Gmail may hand the server's own header back in angle brackets, so the test is what it
    # parses to, not how it is spelt.
    if "reply-to" in headers:
        found = email.utils.getaddresses([_unfold(headers["reply-to"]) or ""])
        own = was_from.reply_to.strip().casefold()
        if not own or [(name, address.casefold()) for name, address in found] != [("", own)]:
            raise GmailError(
                "this draft has a Reply-To, which an update would drop: edit it in Gmail"
            )
    sender = was_from if from_address is None else sender_for(entries, from_address)
    body, html_body, signed = _signed(sender, body, html_body, include_signature)
    raw = mime.build_raw_message(
        to,
        subject,
        body,
        cc,
        bcc,
        _unfold(headers.get("in-reply-to")),
        _unfold(headers.get("references")),
        html_body,
        **_written_by(sender),
    )
    draft = session.request("PUT", path, json={"message": _in_thread(raw, old.get("threadId"))})
    return {
        "draft_id": draft.get("id"),
        "message_id": draft.get("message", {}).get("id"),
        "thread_id": draft.get("message", {}).get("threadId"),
        **_from_written(session, draft.get("message", {}).get("id"), sender.address),
        "to": list(to),
        "subject": subject,
        **signed,
    }


def delete_draft(session: Session, draft_id: str) -> dict:
    """Permanent: Gmail doesn't move a deleted draft to Trash."""
    session.request("DELETE", f"/drafts/{_id(draft_id)}")
    return {"deleted_draft_id": draft_id, "permanent": True}


# Sending mail. Offered only for a mailbox signed in with --send.


def _sent(session: Session, message: dict, expected: str, **details) -> dict:
    return {
        "sent": True,
        "message_id": message.get("id"),
        "thread_id": message.get("threadId"),
        **_from_written(session, message.get("id"), expected),
        **details,
    }


def _send(
    session: Session,
    to: Sequence[str],
    subject: str,
    body: str,
    cc: Sequence[str],
    bcc: Sequence[str],
    original: RepliedTo,
    html_body: str | None,
    attachments: Sequence[mime.Attachment] = (),
    inline: Sequence[mime.Inline] = (),
    *,
    sender: Sender,
) -> dict:
    """Build a message from `sender` and send it. It can't be recalled."""
    if not body and not html_body and not attachments:
        raise GmailError("a message needs a body")
    raw = mime.build_raw_message(
        to,
        subject,
        body,
        cc,
        bcc,
        original.in_reply_to,
        original.references,
        html_body,
        attachments,
        inline=inline,
        **_written_by(sender),
    )
    message = session.request("POST", "/messages/send", json=_in_thread(raw, original.thread_id))
    return _sent(
        session, message, sender.address, to=list(to), cc=list(cc), bcc=list(bcc), subject=subject
    )


def send_message(
    session: Session,
    to: Sequence[str],
    subject: str,
    body: str,
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    reply_to_message_id: str | None = None,
    html_body: str | None = None,
    quote_original: bool = True,
    *,
    include_signature: bool = False,
    attachments: Sequence[dict] = (),
    from_address: str | None = None,
) -> dict:
    """Send a new message from the mailbox's default address, or the one `from_address`
    names; with a message id, in that message's thread as a reply to it, with that message
    quoted after the body unless `quote_original` is false."""
    if not reply_to_message_id:
        _sendable(to, body, html_body, attachments, cc, bcc, subject)
        sender = _sender(session, from_address)
        attached = _attached(session, attachments, html_body)
        check_pictures(attached.pictures)
        body, html_body, signed = _signed(sender, body, html_body, include_signature)
        sent = _send(
            session,
            to,
            subject,
            body,
            cc,
            bcc,
            RepliedTo(),
            html_body,
            attached.files,
            attached.pictures,
            sender=sender,
        )
        pictures = {"inline_pictures": _pictured(attached.pictures)} if attached.pictures else {}
        return {**sent, **pictures, **signed, **_named(attached.files)}
    check_from_address(from_address)
    original = _replied_to(session, reply_to_message_id)
    subject = subject or mime.reply_subject(original.subject)
    _sendable(to, body, html_body, attachments, cc, bcc, subject)
    return _send_reply(
        session,
        reply_to_message_id,
        to,
        subject,
        body,
        cc,
        bcc,
        original,
        html_body,
        quote_original,
        include_signature,
        attachments,
        sender=reply_sender(senders(session), original.headers, from_address),
    )


def _sendable(
    to: Sequence[str],
    body: str,
    html_body: str | None,
    attachments: Sequence[dict] = (),
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    subject: str = "",
) -> None:
    """Refuse a message with nothing of its own to say or carry, nobody to go to, or an
    address or subject it can't carry, before anything is fetched for it: a signature or a
    quote alone isn't a message."""
    if not body and not html_body and not attachments:
        raise GmailError("a message needs a body")
    if not to:
        raise mime.DraftError("a message needs at least one To address")
    mime.check_envelope(to, cc, bcc, subject)


def _send_reply(
    session: Session,
    message_id: str,
    to: Sequence[str],
    subject: str,
    body: str,
    cc: Sequence[str],
    bcc: Sequence[str],
    original: RepliedTo,
    html_body: str | None,
    quote_original: bool,
    include_signature: bool = False,
    attachments: Sequence[dict] = (),
    *,
    sender: Sender,
) -> dict:
    _sendable(to, body, html_body, attachments, cc, bcc, subject)
    attached = _attached(session, attachments, html_body)
    check_pictures(attached.pictures)
    body, html_body, signed = _signed(sender, body, html_body, include_signature)
    said = Body(body, html_body)
    if quote_original:
        said = _quoting(session, message_id, original.size, body, html_body)
        check_pictures(attached.pictures, said.inline)
        _within_limit(attached.everything, said)
    inline = (*said.inline, *attached.pictures)
    sent = _send(
        session,
        to,
        subject,
        said.text,
        cc,
        bcc,
        original,
        said.html,
        attached.files,
        inline,
        sender=sender,
    )
    listed = quote_original or attached.pictures
    pictures = {"inline_pictures": _pictured(inline)} if listed else {}
    return {
        **sent,
        "quoted_original": quote_original,
        **pictures,
        **signed,
        **_named(attached.files),
    }


def send_draft(session: Session, draft_id: str) -> dict:
    """Send a draft as it stands, and say who it went to. Gmail removes it from Drafts.

    A draft written in Gmail can have any From address; one that isn't an address Gmail
    lists as this mailbox's is refused, so nothing this server sends comes from anywhere else.
    """
    draft = session.request(
        "GET",
        f"/drafts/{_id(draft_id)}",
        params={"format": "metadata"},  # drafts.get takes no list of headers to return
    )
    headers = {
        name: _unfold(value) or ""
        for name, value in mime.headers_of(draft.get("message", {}).get("payload", {})).items()
    }
    sender = draft_sender(senders(session), headers)
    if sender is None:
        raise GmailError(
            "this draft's From isn't one of this mailbox's addresses alone: send it from Gmail"
        )
    message = session.request("POST", "/drafts/send", json={"id": draft_id})
    return _sent(
        session,
        message,
        sender.address,
        draft_id=draft_id,
        to=_addresses(headers.get("to")),
        cc=_addresses(headers.get("cc")),
        bcc=_addresses(headers.get("bcc")),
        subject=headers.get("subject", ""),
    )


def _addresses(*values: str | None) -> list[str]:
    """The bare addresses in some address headers, in order, each once."""
    found = [address for _, address in email.utils.getaddresses([v for v in values if v])]
    return list(dict.fromkeys(address for address in found if "@" in address))


def reply_recipients(
    headers: dict[str, str], own: frozenset[str], reply_all: bool
) -> tuple[list, list]:
    """Who a reply goes to, as (To, Cc), from the original's headers.

    To is the sender, or the Reply-To address when there is one. A reply to a message this
    mailbox sent goes to that message's recipients. Replying to all adds everyone else the
    original went to as Cc. `own` is the mailbox's addresses, casefolded: none of them is ever
    a recipient, and a message from any of them is one this mailbox sent.
    """

    def others(addresses: list[str], *, besides: Sequence[str] = ()) -> list[str]:
        skip = {*own, *(address.casefold() for address in besides)}
        return [address for address in addresses if address.casefold() not in skip]

    senders = _addresses(headers.get("from"))
    if senders and all(address.casefold() in own for address in senders):
        to = others(_addresses(headers.get("to")))
        rest = _addresses(headers.get("cc"))
    else:
        to = others(_addresses(headers.get("reply-to")) or senders)
        rest = _addresses(headers.get("to"), headers.get("cc"))
    return to, others(rest, besides=to) if reply_all else []


def reply(
    session: Session,
    message_id: str,
    body: str,
    reply_all: bool = False,
    to: Sequence[str] = (),
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    html_body: str | None = None,
    quote_original: bool = True,
    *,
    include_signature: bool = False,
    attachments: Sequence[dict] = (),
    from_address: str | None = None,
) -> dict:
    """Send a reply in the message's thread, with the message quoted after the body unless
    `quote_original` is false. `to` and `cc`, when given, replace the recipients worked out
    from the original.

    The caller's arguments are all the owner sees before approving, so a reply that would go
    anywhere but the address in From (a Reply-To, or the recipients of a message this mailbox
    sent) is refused until `to` names where it should go.
    """
    check_from_address(from_address)
    mime.check_envelope(to, cc, bcc)  # before anything is fetched
    original = _replied_to(session, message_id)
    entries = senders(session)
    default_to, default_cc = reply_recipients(original.headers, _own(entries), reply_all)
    if not to:
        if not default_to:
            raise GmailError("there is nobody to reply to: give the recipients in `to`")
        written_by = set(_listed(original.headers.get("from")))
        if {address.casefold() for address in default_to} != written_by:
            raise GmailError(
                f"this reply would go to {', '.join(default_to)}, not to the address the "
                "message is from: give `to` to say who gets it"
            )
    to = list(to) or default_to
    going_to = {address.casefold() for address in _addresses(*to)}
    cc = list(cc) or [address for address in default_cc if address.casefold() not in going_to]
    subject = mime.reply_subject(original.subject)
    return _send_reply(
        session,
        message_id,
        to,
        subject,
        body,
        cc,
        bcc,
        original,
        html_body,
        quote_original,
        include_signature,
        attachments,
        sender=reply_sender(entries, original.headers, from_address),
    )


def _too_large(size: int) -> GmailError:
    limit = MAX_FORWARD_BYTES // 1_000_000
    return GmailError(
        f"this message is too large to forward ({size // 1_000_000} MB; the limit is {limit} "
        "MB): forward it from Gmail"
    )


def forward(
    session: Session,
    message_id: str,
    to: Sequence[str],
    body: str = "",
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    html_body: str | None = None,
    *,
    include_signature: bool = False,
    from_address: str | None = None,
) -> dict:
    """Send the message on to someone else, in its thread, with its text and attachments
    after `body`. An original with an HTML version keeps it, with the pictures it shows."""
    check_from_address(from_address)
    listed = session.request("GET", f"/messages/{_id(message_id)}", params={"format": "full"})
    size = listed.get("sizeEstimate") or 0
    if size > MAX_FORWARD_BYTES:
        raise _too_large(size)
    if not to:
        raise GmailError("a forward needs at least one To address")
    mime.check_envelope(to, cc, bcc)
    sender = _sender(session, from_address)
    raw = _whole(session, message_id)
    if len(raw) > MAX_FORWARD_BYTES:
        raise _too_large(len(raw))
    try:
        original = mime.read_original(raw)
    except ValueError as error:  # a header the parser refuses, such as a name with a line break
        raise GmailError(
            "this message can't be read to forward it: forward it from Gmail"
        ) from error
    files = (*original.attachments, *(picture.file for picture in original.inline))
    carried = Counter(file.filename for file in files)
    left_behind = Counter(mime.listed_files(listed.get("payload", {}))) - carried
    if left_behind:
        raise GmailError(
            f"a forward would leave behind {', '.join(sorted(left_behind))}, which couldn't be "
            "read out of the message: forward it from Gmail"
        )
    body, html_body, signed = _signed(sender, body, html_body, include_signature)
    sent = _send(
        session,
        to,
        mime.forward_subject(_unfold(original.subject) or ""),
        mime.forwarded_text(body or mime.html_to_text(html_body or ""), original),
        cc,
        bcc,
        RepliedTo(thread_id=listed.get("threadId")),
        mime.forwarded_html(html_body or mime.text_as_html(body), original),
        original.attachments,
        original.inline,
        sender=sender,
    )
    return {
        **sent,
        **signed,
        "attachments": [a.filename for a in original.attachments],
        "inline_pictures": _pictured(original.inline),
    }
