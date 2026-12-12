"""Build the RFC 2822 message for a draft or a send, and read bodies out of Gmail's message
payloads."""

import base64
import email
import email.policy
import email.utils
import html
import html.parser
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage, Message, MIMEPart

MAX_BODY_CHARS = 20_000
# The most HTML of one message a read returns. Markup runs several times the length of the
# text it shows.
MAX_HTML_CHARS = 100_000
# Characters a header value must not contain: everything str.splitlines() breaks on, and NUL.
FORBIDDEN_IN_HEADERS = frozenset("\r\n\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029\x00")


class DraftError(ValueError):
    """A draft's fields are unusable; the message says which."""


def _clean_header(name: str, value: str) -> str:
    if any(char in FORBIDDEN_IN_HEADERS for char in value):
        raise DraftError(f"{name} contains a line break or control character")
    return value


def _ascii_address(name: str, address: str) -> None:
    """Refuse an address with a character outside ASCII, such as `a@bücher.example`. A header
    can't carry one as it stands, and building the message would fail without saying which
    address it was. A name beside the address may hold any character."""
    if not address.isascii():
        raise DraftError(
            f"{name} has an address with a character outside ASCII, which this server can't "
            f"write: {address!r}. For a domain, give its ASCII form, which starts xn--"
        )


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
        _ascii_address(name, address)
        cleaned.append(value.strip())
    return ", ".join(cleaned)


def check_envelope(
    to: Sequence[str], cc: Sequence[str] = (), bcc: Sequence[str] = (), subject: str = ""
) -> None:
    """Refuse recipients or a subject a message can't carry, as building it would, so a
    caller can say no before it fetches anything for the message."""
    for name, values in (("To", to), ("Cc", cc), ("Bcc", bcc)):
        _clean_addresses(name, values)
    _clean_header("Subject", subject)


# Unicode categories a file's name must not hold: control characters, lone surrogates, and
# line and paragraph separators.
UNUSABLE_IN_A_NAME = frozenset({"Cc", "Cs", "Zl", "Zp"})
# Characters that change the direction of the text after them, so a name could disguise the
# address beside it. Joiners, which some scripts need inside a name, are left alone.
DIRECTION_MARKS = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def sender_shown(from_header: str) -> str:
    """A From header as a person reads it: on one line, with an encoded name decoded. Empty
    for a header the email package can't read."""
    if not isinstance(from_header, str) or not from_header.strip():
        return ""
    unfolded = " ".join(from_header.split())  # Gmail may hand a long header back folded
    try:
        return str(email.policy.default.header_factory("From", unfolded))
    except Exception:  # a header that can't be read is shown as nothing, not as an error
        return ""


@dataclass(frozen=True)
class Attachment:
    """A file carried by a message: its name, its MIME type and its bytes."""

    filename: str
    mime_type: str
    data: bytes
    charset: str | None = None


@dataclass(frozen=True)
class Inline:
    """A picture an HTML body shows inside its text, by the Content-ID the HTML names."""

    content_id: str  # without the angle brackets
    file: Attachment


@dataclass(frozen=True)
class Original:
    """What a forward or a quoting reply carries of the message it answers or sends on."""

    sender: str
    date: str
    subject: str
    to: str
    cc: str
    text: str
    attachments: tuple[Attachment, ...]
    html: str = ""  # the original's own HTML version, as it came; empty when it has none
    inline: tuple[Inline, ...] = ()  # the pictures that HTML shows


def _sender_header(name: str, address: str) -> Address:
    """A From header's value from a name and an address, each as Gmail's settings hold it."""
    _clean_header("From", name)
    _clean_header("From", address)
    local, at, domain = address.rpartition("@")
    if not at or not local or not domain:
        raise DraftError(f"From has an address without @: {address!r}")
    _ascii_address("From", address)
    return Address(display_name=name, username=local, domain=domain)


def build_raw_message(
    to: Sequence[str],
    subject: str,
    body: str,
    cc: Sequence[str] = (),
    bcc: Sequence[str] = (),
    in_reply_to: str | None = None,
    references: str | None = None,
    html_body: str | None = None,
    attachments: Sequence[Attachment] = (),
    inline: Sequence[Inline] = (),
    *,
    sender: tuple[str, str] | None = None,
    reply_to: str | None = None,
) -> str:
    """Return the message as base64url text, the form Gmail's `raw` field takes.

    The message carries a plain and an HTML version, each made from the other when only one
    is given, and both empty when neither is. Text alone would do for a recipient, but Gmail
    opens a draft that has no HTML version in its plain-text mode, and mail sent from that
    mode goes out with a line break every 70 characters or so (seen 2026-12-11). `inline`
    pictures travel beside the HTML version, which shows them by Content-ID; with no
    `html_body` given they are left out.

    With no `sender` the message has no From header. Gmail writes one on whatever is stored
    or sent through the mailbox's own sign-in: the mailbox's default address, with the name
    its owner's mail carries. `sender` is a name and an address, for mail from another of
    the mailbox's addresses: Gmail keeps a From it has verified and adds no name to it.
    `reply_to` is an address for a Reply-To header, which Gmail never adds itself.
    """
    if not to:
        raise DraftError("a message needs at least one To address")
    if not body and html_body:
        body = html_to_text(html_body)
    message = EmailMessage(policy=email.policy.SMTP)
    if sender:
        message["From"] = _sender_header(*sender)
    if reply_to:
        message["Reply-To"] = _clean_addresses("Reply-To", [reply_to])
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
    message.add_alternative(html_body or text_as_html(body), subtype="html")
    if html_body:
        for picture in inline:
            maintype, _, subtype = picture.file.mime_type.partition("/")
            name = _clean_header("a picture's name", picture.file.filename)
            list(message.iter_parts())[-1].add_related(
                picture.file.data,
                maintype=maintype,
                subtype=subtype,
                cid=f"<{_content_id(picture.content_id)}>",
                disposition="inline",
                filename=name or None,  # None, the default, gives the part no name
            )
    for attachment in attachments:
        maintype, _, subtype = attachment.mime_type.partition("/")
        message.add_attachment(
            attachment.data,
            maintype=maintype,
            subtype=subtype,
            filename=_clean_header("an attachment's name", attachment.filename),
        )
        if attachment.charset:
            list(message.iter_parts())[-1].set_param("charset", attachment.charset)
    return base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")


def forward_subject(subject: str) -> str:
    return subject if subject.lower().startswith(("fwd:", "fw:")) else f"Fwd: {subject}"


MIME_TYPE = re.compile(r"[a-z0-9!#$&^_.+-]+/[a-z0-9!#$&^_.+-]+")
CHARSET = re.compile(r"[A-Za-z0-9._:-]{1,40}")


# A Content-ID as it may be written back into a header and matched in HTML: visible ASCII with
# no angle brackets, so it can't end the header's own brackets or add a line.
CONTENT_ID = re.compile(r"[!-;=?-~]{1,255}")


def _content_id(value: str) -> str:
    if not CONTENT_ID.fullmatch(value):
        raise DraftError("a picture's Content-ID has characters a header can't carry")
    return value


# Where HTML points at a picture: a src or background attribute, or url(...) in a style. Text,
# a comment or another attribute that only mentions the id doesn't make a part a picture.
# Each run of spaces has one way to match, so a long run costs time in step with its length:
# a second optional run beside the first would be tried at every split of it.
_QUOTE = r"""(?:(?:["']|&quot;|&\#39;)\s*)?"""
_POINTS_AT = rf"""(?i:\b(?:src|background)\s*=\s*{_QUOTE}cid:|url\(\s*{_QUOTE}cid:)"""


# What ends an id: a quote, plain or as an entity, a space, or the end of a url(...) or a tag.
_ENDS = r"""(?=["'\s)>]|(?i:&quot;|&\#39;)|$)"""


def _shown_by(part: MIMEPart, markup: str) -> str:
    """The Content-ID under which this HTML shows this part as a picture, or nothing."""
    if part.get_content_maintype() != "image":
        return ""
    content_id = str(part.get("Content-ID", "")).strip().removeprefix("<").removesuffix(">")
    if not CONTENT_ID.fullmatch(content_id):
        return ""
    return content_id if shows_picture(markup, content_id) else ""


def shows_picture(markup: str, content_id: str) -> bool:
    """Whether this HTML points at the picture with this Content-ID: the whole id, not the
    start of a longer one, so a file isn't hidden as a picture."""
    return re.search(_POINTS_AT + re.escape(content_id) + _ENDS, markup) is not None


def _pictures(part: MIMEPart, markup: str):
    """Each part the HTML shows inside its text, not looking inside an attached message."""
    if part.get_content_maintype() == "multipart":
        for inner in part.iter_parts():
            yield from _pictures(inner, markup)
    elif _shown_by(part, markup):
        yield part


def _file_parts(part: MIMEPart, markup: str = ""):
    """Every part of a message that is a file, wherever it sits: mail programs nest them
    differently. An attached message is one file, and its own attachments stay inside it.

    A part with a name, or marked as an attachment, is a file whatever its type. Without
    either, plain text and HTML are the body, a picture with a Content-ID that the HTML
    doesn't show is left out, and anything else (a nameless PDF, a calendar invite) is still
    a file. A picture the HTML does show travels beside it and is not a file here.
    """
    kind = part.get_content_maintype()
    if kind == "multipart":
        for inner in part.iter_parts():
            yield from _file_parts(inner, markup)
    elif _shown_by(part, markup):
        return  # travels beside the HTML that shows it, not as a file
    elif kind == "message" or part.get_filename() or part.get_content_disposition() == "attachment":
        yield part
    elif part.get_content_type() in ("text/plain", "text/html"):
        return
    elif not (kind == "image" and part.get("Content-ID")):
        yield part


def _attachment(part: MIMEPart, index: int) -> Attachment:
    """One file with its bytes as they were sent. An attached message goes as a file, and a
    type that can't be written back becomes a plain binary one."""
    if part.get_content_maintype() == "message":
        inner = part.get_payload()
        blocks = [b for b in inner if isinstance(b, Message)] if isinstance(inner, list) else []
        if part.get_content_type() == "message/rfc822" and blocks:
            data = blocks[0].as_bytes()
        else:  # a delivery report and the like: several blocks of headers
            data = b"\n".join(block.as_bytes() for block in blocks) or part.as_bytes()
        return Attachment(
            part.get_filename() or f"attached-{index}.eml", "application/octet-stream", data
        )
    data = _decoded(part)
    kind = part.get_content_type()
    if not MIME_TYPE.fullmatch(kind):
        kind = "application/octet-stream"
    charset = _carriable(part.get_content_charset()) if kind.startswith("text/") else None
    return Attachment(part.get_filename() or f"attachment-{index}", kind, data, charset)


def _decoded(part: MIMEPart) -> bytes:
    """A part's content as bytes, its transfer encoding undone; nothing for a multipart."""
    data = part.get_payload(decode=True)
    return data if isinstance(data, bytes) else b""


def _text_of(part: MIMEPart) -> str:
    try:
        return part.get_content()
    except LookupError, UnicodeError:  # a charset Python doesn't know
        return _decoded(part).decode("utf-8", errors="replace")


def read_original(raw: bytes) -> Original:
    """The headers, text, HTML and files of a whole message, for forwarding it.

    A picture the HTML shows by Content-ID is kept apart from the files, to travel beside
    that HTML. One with a Content-ID the HTML doesn't use is a file if it has a name, and is
    left out if it has none.
    """
    message = email.message_from_bytes(raw, policy=email.policy.default)
    plain = message.get_body(preferencelist=("plain",))
    formatted = message.get_body(preferencelist=("html",))
    markup = _text_of(formatted) if formatted is not None else ""
    text = _text_of(plain) if plain is not None else html_to_text(markup)
    return Original(
        sender=str(message.get("From", "")),
        date=str(message.get("Date", "")),
        subject=str(message.get("Subject", "")),
        to=str(message.get("To", "")),
        cc=str(message.get("Cc", "")),
        text=text,
        attachments=tuple(
            _attachment(part, index) for index, part in enumerate(_file_parts(message, markup), 1)
        ),
        html=markup,
        inline=tuple(
            Inline(_shown_by(part, markup), _picture(part)) for part in _pictures(message, markup)
        ),
    )


def _picture(part: MIMEPart) -> Attachment:
    kind = part.get_content_type()
    if not MIME_TYPE.fullmatch(kind):
        kind = "application/octet-stream"
    return Attachment(part.get_filename() or "", kind, _decoded(part))


def listed_files(part: dict) -> list[str]:
    """The file names Gmail lists for a message, not looking inside an attached message."""
    names = [part["filename"]] if part.get("filename") else []
    if (part.get("mimeType") or "").startswith("message/"):
        return names
    return names + [name for inner in part.get("parts", []) for name in listed_files(inner)]


def _forwarded_headers(original: Original) -> list[str]:
    return [
        "---------- Forwarded message ---------",
        f"From: {original.sender}",
        f"Date: {original.date}",
        f"Subject: {original.subject}",
        f"To: {original.to}",
        *([f"Cc: {original.cc}"] if original.cc else []),
    ]


def forwarded_text(comment: str, original: Original) -> str:
    """The body of a forward: the sender's comment, then the original as Gmail lays it out."""
    lines = [*_forwarded_headers(original), "", original.text]
    return (f"{comment}\n\n" if comment else "") + "\n".join(lines)


_INDENT = re.compile(r"^ +", re.MULTILINE)
_SPACES = re.compile(r" {2,}")
TAB_AS_SPACES = "    "


def text_as_html(text: str) -> str:
    """Plain text as HTML that shows the same characters, line breaks and spacing.

    HTML shows a run of spaces as one and drops those that start a line, so indented lines
    and columns set out with spaces would close up. The spaces that would be lost are written
    as non-breaking ones, and a tab as four spaces. A style such as `white-space: pre-wrap`
    would do the same only where a mail program keeps styles."""
    shown = html.escape(text.replace("\t", TAB_AS_SPACES))
    shown = _INDENT.sub(lambda run: "&nbsp;" * len(run.group()), shown)
    shown = _SPACES.sub(lambda run: " " + "&nbsp;" * (len(run.group()) - 1), shown)
    return shown.replace("\n", "<br>")


def forwarded_html(comment_html: str, original: Original) -> str:
    """The HTML version of a forward: the comment as given, the original's headers as text,
    then the original's own HTML as it came, or its text where it has none.

    Only the original's HTML body is passed on as markup. Its headers are escaped, since a
    Subject or a name is text whoever wrote it. The markup is not cleaned: the recipient's mail
    program treats it as it would have treated the original.
    """
    headers = [html.escape(line) for line in _forwarded_headers(original)]
    if original.html:
        quoted = f"<div>{'<br>'.join(headers)}<br><br></div>{original.html}"
    else:
        shown = "\n".join([*headers, "", html.escape(original.text)])
        quoted = f'<pre style="white-space: pre-wrap">{shown}</pre>'
    return f"{comment_html}<br>{quoted}" if comment_html else quoted


QUOTE_STYLE = ' style="margin:0 0 0 .8ex;border-left:1px solid #ccc;padding-left:1ex"'


def _attribution(original: Original) -> str:
    # One line whatever the headers hold: a line break in a name would leave text unmarked.
    when = f"On {original.date}, " if original.date else ""
    return " ".join(f"{when}{original.sender} wrote:".split())


def quoted_text(body: str, original: Original) -> str:
    """The body of a reply: the sender's text, then the original with each line marked `>`."""
    lines = [
        f">{line}" if line.startswith(">") else f"> {line}".rstrip()
        for line in original.text.rstrip().splitlines()
    ]
    return (f"{body}\n\n" if body else "") + "\n".join([_attribution(original), *lines])


def quoted_html(body_html: str, original: Original) -> str:
    """The HTML version of a reply: the body as given, then the original's own HTML as it
    came, or its text where it has none, set off as a quotation.

    As in a forward, only the original's HTML body is passed on as markup, uncleaned; the
    line saying who wrote it is escaped.
    """
    inner = original.html or (
        f'<pre style="white-space: pre-wrap">{html.escape(original.text.rstrip())}</pre>'
    )
    quoted = (
        f"<div>{html.escape(_attribution(original))}<br></div>"
        f"<blockquote{QUOTE_STYLE}>{inner}</blockquote>"
    )
    return f"{body_html}<br>{quoted}" if body_html else quoted


def has_content(markup: str) -> bool:
    """Whether some HTML shows anything: text, or a picture."""
    return bool(html_to_text(markup).strip()) or "<img" in markup.lower()


def signed(body: str, html_body: str | None, signature: str) -> tuple[str, str]:
    """A body with the mailbox's signature after it, as (text, HTML). The signature is HTML,
    as Gmail's settings hold it; the text version sets it off with the usual "-- " line."""
    said = body or html_to_text(html_body or "")
    words = html_to_text(signature)  # none when the signature is a picture alone
    text = ((f"{said}\n\n" if said else "") + f"-- \n{words}") if words else said
    shown = html_body or text_as_html(body)
    markup = (f"{shown}<br>" if shown else "") + f'<div class="gmail_signature">{signature}</div>'
    return text, markup


def reply_subject(subject: str) -> str:
    return subject if subject.lower().startswith("re:") else f"Re: {subject}"


def headers_of(payload: dict) -> dict[str, str]:
    """Header name (lower case) to value, first occurrence wins."""
    result: dict[str, str] = {}
    for header in payload.get("headers", []):
        result.setdefault(header["name"].lower(), header["value"])
    return result


def _carriable(charset: str | None) -> str | None:
    """A charset's name when it is one a header can carry; otherwise nothing."""
    return charset if charset and CHARSET.fullmatch(charset) else None


def part_charset(part: dict) -> str | None:
    """The charset a part's Content-Type names, when it is one a header can carry. The one
    place a charset is read out of a part Gmail lists; the first usable one wins."""
    content_type = headers_of(part).get("content-type", "")
    for param in content_type.split(";")[1:]:
        key, _, value = param.strip().partition("=")
        if key.lower() == "charset" and (found := _carriable(value.strip('"'))):
            return found
    return None


def usable_file_name(name: str) -> bool:
    """Whether a file's name is safe to show a recipient: no control character, and no mark
    that reorders the text so that one extension reads as another."""
    return not any(
        unicodedata.category(char) in UNUSABLE_IN_A_NAME or char in DIRECTION_MARKS for char in name
    )


# RFC 2047's form for text outside ASCII in a header: =?charset?b-or-q?text?=. This is the
# looser pattern Python's email package decodes by when it writes a file's name, which takes
# an empty charset and spaces in the text.
ENCODED_WORD = re.compile(r"=\?[^?]*\?[bBqQ]\?.*?\?=")


def holds_encoded_word(name: str) -> bool:
    """Whether a file's name holds an encoded word, which a mail program may decode and
    show as some other name."""
    return bool(ENCODED_WORD.search(name))


def _decode_part(part: dict, *, body: bool = True) -> str:
    """A part's text. A body part is read as UTF-8 when its bytes are UTF-8, whatever charset
    its headers name: Gmail hands a body back in UTF-8 and leaves the sender's Content-Type
    as it came, so trusting the header turns `ó` into `Ã³`. Bytes that aren't UTF-8 are read
    in the named charset. So is a body whose header names an ISO-2022 charset, when its bytes
    are all ASCII: that family writes Japanese and Korean in ASCII bytes with escape codes,
    which are valid UTF-8 as they stand and would read as the codes. A file's bytes are the
    sender's own, so `body=False` trusts the header."""
    data = part.get("body", {}).get("data")
    if not data:
        return ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    escape_coded = (part_charset(part) or "").lower().startswith("iso-2022") and raw.isascii()
    if body and not escape_coded:
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode(part_charset(part) or "utf-8", errors="replace")
    except LookupError, UnicodeError:
        return raw.decode("utf-8", errors="replace")


def attachment_parts(payload: dict) -> list[dict]:
    """The parts of a message that are files, in order."""
    return [part for part in _walk(payload) if part.get("filename")]


def decode_text(part: dict, data: str) -> str:
    """Base64url `data` as text, in the charset the part's headers name."""
    return _decode_part({**part, "body": {"data": data}}, body=False)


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
    that a rebuild of it from its text would drop."""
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
    """Plain-text body (HTML converted if there is no text part), and each attachment's
    name, type, size and the part id that downloads it."""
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
    truncated = len(text) > limit
    return {"text": text[:limit], "truncated": truncated, "attachments": _listed(parts)}


def _listed(parts: list[dict]) -> list[dict]:
    return [
        {
            "part_id": p.get("partId"),
            "filename": p["filename"],
            "mime_type": p.get("mimeType"),
            "size": p.get("body", {}).get("size"),
        }
        for p in parts
        if p.get("filename")
    ]


def body_html(payload: dict, limit: int = MAX_HTML_CHARS) -> dict:
    """The HTML version of a body as it came, and the attachments as `body_text` lists them.

    A message with no HTML version comes back as `body_text` gives it, with an empty `html`
    beside the text.
    """
    parts = list(_walk(payload))
    found = (
        _decode_part(p) for p in parts if p.get("mimeType") == "text/html" and not p.get("filename")
    )
    markup = "\n".join(part for part in found if part)
    if not markup:
        return {"html": "", **body_text(payload)}
    return {
        "html": markup[:limit],
        "truncated": len(markup) > limit,
        "attachments": _listed(parts),
    }
