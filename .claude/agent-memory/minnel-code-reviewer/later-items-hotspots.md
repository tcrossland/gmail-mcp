---
name: later-items-hotspots
description: Weak spots in view_url links, include_signature and new attachments (gmail.linked, _signed, _attached, server.NewAttachment, remote.MAX_REQUEST_BYTES), from the 2026-12-10 reviews of feat/later-items
metadata:
  type: project
---

Reviewed 2026-12-10, branch feat/later-items: 331a1bc, then the fix commit bf89284 (plan
docs/plans/later-items.md). Re-check each against the current code before citing it.
Sending: [[send-hotspots]]. HTTP server: [[remote-hotspots]].

What held up (probed with hand-written input):
- No new send path: `_attached` only GETs; `create_draft` with files POSTs `/drafts` only.
- `_view_url`: ids pass `ID`, the address is percent-quoted, a `view_url` already in a result
  is overwritten, non-string ids give no link. Only `gmail._sent` writes a `sent` key, which
  is what turns the compose link off for `send_draft`.
- Attachment `mime_type`: anything not matching `mime.MIME_TYPE`, or `multipart/*` or
  `message/*`, becomes `application/octet-stream`; a line break can't reach Content-Type.
- `has_content` / `html_to_text` on 1 MB of `<`: 0.4 s; `HEX` and `ID` fullmatch are linear.
- Server wiring: dropping `include_signature` or `attachments` from any one of the five tool
  wrappers failed a test (eight mutants).
- HTTP body limit (mcp 2.3.0 `transport_security.RequestBodyLimitMiddleware`, 16 MiB since
  bf89284): it sits inside `require_bearer`. Driving the ASGI app by hand with 20 MiB and no
  token, or a wrong one, gave 401 with `receive` never called. With the token, a chunked body
  with no Content-Length and one with a false small Content-Length both got 413: the
  middleware counts the bytes it reads as well as checking the header.

Closed by bf89284 (each checked): the sent draft's link, the 4 MiB limit, the lost charset
(`mime.part_charset`), unknown `NewAttachment` keys (`extra="forbid"`), control characters
and U+202A-E / U+2066-9 in a name (`mime.usable_file_name`), line-wrapped base64, empty
content, an empty attachments response when Gmail gave a size, the three wiring mutants, the
ADR 0006 line, and "-- " on a picture-only signature.

Still open at bf89284:
- Memory: one `send_message` over HTTP with a 10 MB file peaked at about 107 MB of Python
  allocations (tracemalloc, fake Gmail). `cloudrun.deploy_service` sets no `--memory` or
  `--concurrency`, so 512 MiB and 80 requests an instance: four or so such calls at once from
  the token holder can end the instance mid-send.
- Names that still pass `usable_file_name`: `=?utf-8?b?..?=` (a reader may decode it to
  another name than the result shows), U+200F, U+061C, U+200B, U+FEFF.
- `part_charset` splits on `;` without regard for quotes: `name="a;charset=evil.txt"` yields
  `evil.txt`. Bounded by `mime.CHARSET`, and the sender could name any charset anyway. It is
  the third charset reader in mime.py (`_decode_part`, and `get_content_charset` in the
  forward path).
- Surviving mutant: `_new_attachment` passing the charset for a non-text type too.
- A mailbox file of size 0 is still attached empty, while empty `content` is refused.
- Cheap refusals (bad To/Cc, line break in Subject, bad `reply_to_message_id` on
  create_draft) still come after the fetches; the plan records this as left.
- The two limit tests in tests/test_remote.py go through TestClient, which sets
  Content-Length: the streamed count is the SDK's, not covered by a project test.

Unverified against real Gmail or claude.ai (owner): the `#all/<thread id>` link, also for a
thread in Trash or Spam; whether `messages.send` and `drafts.create` take a raw JSON body
near 10 MB of files plus a quoted 10 MB original (no combined check); a 12 MB download.

**Why:** these four features add the first tool arguments that carry files, and the first
value (the signature) put into HTML unescaped by design.
**How to apply:** start any review touching `linked`, `_signed`, `_attached`,
`_attachment_part`, `NewAttachment` or `MAX_REQUEST_BYTES` here. A mutation run over a
scratch copy (repo `.venv` python, `PYTHONPATH=<copy>/src`) takes about 6 s a mutant. To see
what the bearer check reads, call `remote.build_http_app`'s app with a hand-written `receive`
that counts its calls; one app can run its lifespan only once, so one TestClient per app.
