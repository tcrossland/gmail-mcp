"""Build the RFC 2822 message for a draft, and read bodies out of Gmail's message payloads."""

import base64
import email.policy
import email.utils
import html.parser
from collections.abc import Sequence
from email.message import EmailMessage

MAX_BODY_CHARS = 20_000
# Characters a header value must not contain: everything str.splitlines() breaks on, and NUL.
FORBIDDEN_IN_HEADERS = frozenset("\r\n\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029\x00")


class DraftError(ValueError):
    """A draft's fields are unusable; the message says which."""


def _clean_header(name: str, value: str) -> str:
    if any(char in FORBIDDEN_IN_HEADERS for char in value):
        raise DraftError(f"{name} contains a line break or control character")
    return value


def _clean_addresses(name: str, values: Sequence[str]) -> str:
    cleaned = []
    for value in values:
        _clean_header(name, value)
        _, address = email.utils.parseaddr(value)
        if "@" not in address:
            if "," in value:
                raise DraftError(
                    f"{name} has an entry with a comma: {value!r}. Give each address as its "
                    "own list entry, and put a name that holds a comma in double quotes, as in "
                    '"Smith, John" <john@example.com>'
                )
            raise DraftError(f"{name} has an address without @: {value!r}")
        cleaned.append(value.strip())
    return ", ".join(cleaned)


def build_raw_message(
    from_address: str,
    to: Sequence[str],
    subject: str,
    body: str,
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    in_reply_to: str | None = None,
    references: str | None = None,
) -> str:
    """Return the message as base64url text, the form Gmail's `raw` field takes."""
    if not to:
        raise DraftError("a draft needs at least one To address")
    message = EmailMessage(policy=email.policy.SMTP)
    message["From"] = _clean_addresses("From", [from_address])
    message["To"] = _clean_addresses("To", to)
    if cc:
        message["Cc"] = _clean_addresses("Cc", cc)
    if bcc:
        message["Bcc"] = _clean_addresses("Bcc", bcc)
    message["Subject"] = _clean_header("Subject", subject)
    if in_reply_to:
        message["In-Reply-To"] = _clean_header("In-Reply-To", in_reply_to)
    if references:
        message["References"] = _clean_header("References", references)
    message.set_content(body)
    return base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")


def reply_subject(subject: str) -> str:
    return subject if subject.lower().startswith("re:") else f"Re: {subject}"


def headers_of(payload: dict) -> dict[str, str]:
    """Header name (lower case) to value, first occurrence wins."""
    result: dict[str, str] = {}
    for header in payload.get("headers", []):
        result.setdefault(header["name"].lower(), header["value"])
    return result


def _decode_part(part: dict) -> str:
    data = part.get("body", {}).get("data")
    if not data:
        return ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    content_type = headers_of(part).get("content-type", "")
    charset = "utf-8"
    for param in content_type.split(";")[1:]:
        key, _, value = param.strip().partition("=")
        if key.lower() == "charset" and value:
            charset = value.strip('"')
    try:
        return raw.decode(charset, errors="replace")
    except LookupError, UnicodeError:
        return raw.decode("utf-8", errors="replace")


def _walk(part: dict):
    yield part
    for child in part.get("parts", []) or []:
        yield from _walk(child)


class _TextExtractor(html.parser.HTMLParser):
    # The elements whose text isn't body text. Not `head`: its end tag is optional, so
    # skipping to it can swallow the whole message.
    _SKIP = {"script", "style", "title"}
    _BREAK = {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skipping += 1
        elif tag in self._BREAK:
            self.chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skipping:
            self._skipping -= 1

    def handle_data(self, data):
        if not self._skipping:
            self.chunks.append(data)


def html_to_text(markup: str) -> str:
    extractor = _TextExtractor()
    extractor.feed(markup)
    extractor.close()
    lines = (" ".join(line.split()) for line in "".join(extractor.chunks).splitlines())
    return "\n".join(line for line in lines if line)


def is_text_only(payload: dict) -> bool:
    """Whether a message is nothing but its text: no attachment, inline image or other part
    that a plain-text rebuild of it would drop."""
    for part in _walk(payload):
        if part.get("parts"):
            continue
        kind = part.get("mimeType") or "text/plain"
        if kind not in ("text/plain", "text/html"):
            return False
        if part.get("filename") or part.get("body", {}).get("attachmentId"):
            return False
    return True


def body_text(payload: dict, limit: int = MAX_BODY_CHARS) -> dict:
    """Plain-text body (HTML converted if there is no text part) and attachment names."""
    parts = list(_walk(payload))
    plain = [
        _decode_part(p)
        for p in parts
        if p.get("mimeType") == "text/plain" and not p.get("filename")
    ]
    markup = [
        _decode_part(p) for p in parts if p.get("mimeType") == "text/html" and not p.get("filename")
    ]
    text = "\n".join(t for t in plain if t) or html_to_text("\n".join(markup))
    attachments = [
        {
            "filename": p["filename"],
            "mime_type": p.get("mimeType"),
            "size": p.get("body", {}).get("size"),
        }
        for p in parts
        if p.get("filename")
    ]
    truncated = len(text) > limit
    return {"text": text[:limit], "truncated": truncated, "attachments": attachments}
