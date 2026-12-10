---
name: later-items-hotspots
description: Weak spots in view_url links, include_signature and new attachments (gmail.linked, _signed, _attached, server.NewAttachment), from the 2026-12-10 review of feat/later-items
metadata:
  type: project
---

Reviewed 2026-12-10, branch feat/later-items at 331a1bc (plan docs/plans/later-items.md).
Re-check each against the current code before citing it. Sending: [[send-hotspots]].

What held up (probed with hand-written input):
- No new send path: `_attached` only GETs; `create_draft` with files POSTs `/drafts` only.
- `_view_url`: ids pass `ID`, the address is percent-quoted (CR, LF, `#`, `&`, `+` all
  escaped), a `view_url` already in a result is overwritten, non-string ids give no link.
  `download_attachment` is untouched (its dict has no `thread_id`).
- Attachment `mime_type`: anything not matching `mime.MIME_TYPE`, or `multipart/*` or
  `message/*`, becomes `application/octet-stream`; a line break can't reach Content-Type.
- Attachment name: `_clean_header` refuses CR, LF, NUL, U+2028; the stdlib quotes `"` and `\`.
- `has_content` / `html_to_text` on 1 MB of `<`: 0.4 s; `HEX` and `ID` fullmatch are linear.
- Server wiring: dropping `include_signature` or `attachments` from any one of the five tool
  wrappers failed a test (eight mutants).

Found at 331a1bc (see whether later commits closed them):
- `send_draft`'s result has `draft_id` and `thread_id`, so `linked` gave it the compose link
  for a draft Gmail has just removed.
- `remote.build_http_app` leaves the SDK's `max_request_body_size` at 4 MiB (mcp 2.3.0,
  `transport_security.DEFAULT_MAX_REQUEST_BODY_SIZE`): base64 `content` over about 3.1 MB a
  call got a bare 413 with no alias, while the docs say 10 MB. The limit sits inside
  `require_bearer`, so raising it stays behind the token.
- A text file attached by `message_id`/`part_id` lost its charset (`_new_attachment` builds
  `mime.Attachment` without one; a forward keeps it): latin-1 bytes went out as bare
  `text/plain`.
- `NewAttachment` ignores unknown keys: `mimeType` (the built-in connector's spelling) was
  dropped silently and the file went as octet-stream. `gmail.ATTACHMENT_KEYS` can't fire
  from the server.
- Names that pass: U+202E, `\x01`, `\x7f`, tab, a lone space (parsed back as no name), and
  `=?utf-8?b?..?=`, which a reader decodes to a different name from the one in the result.
- base64 is strict (`validate=True`): unpadded, line-wrapped and urlsafe input are refused
  with "isn't base64"; empty content attaches an empty file. An attachments response with no
  `data` also attaches an empty file.
- Cheap refusals after fetches: a bad To/Cc address, a line break in Subject and a bad
  `reply_to_message_id` (create_draft) are refused only after the files and the send-as
  settings are fetched. Nothing is sent.
- Surviving mutants: `gmail.send_message` with `reply_to_message_id` not passing
  `include_signature`/`attachments` to `_send_reply`; `create_draft` reply quoting an
  unsigned body; `signature_included` missing from `_send_reply`'s result; `kind.lower()`;
  `validate=True`; a caller's `mime_type` over the part's on the mailbox path.
- ADR 0006 "Not offered" still listed new files and signatures, with no "Amended by" line.

Unverified against real Gmail or claude.ai (owner): the `#all/<thread id>` link, also for a
thread in Trash or Spam; whether `messages.send` and `drafts.create` take a raw JSON body
near 10 MB of files plus a quoted 10 MB original (no combined check); a 12 MB download.

**Why:** these four features add the first tool arguments that carry files, and the first
value (the signature) put into HTML unescaped by design.
**How to apply:** start any review touching `linked`, `_signed`, `_attached`,
`_attachment_part` or `NewAttachment` here. A mutation run over a scratch copy (repo `.venv`
python, `PYTHONPATH=<copy>/src`) takes about 6 s a mutant; the HTTP body limit shows only
through `remote.build_http_app` with starlette's `TestClient`.
