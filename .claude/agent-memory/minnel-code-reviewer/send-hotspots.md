---
name: send-hotspots
description: Weak spots in gmail-mcp's opt-in sending tools (--send, gmail.send marker, forward's file walk, reply recipients, send_draft) and download_attachment, from the two 2026-12-10 reviews
metadata:
  type: project
---

Reviewed 2026-12-10 twice: branch feat/send-tools at 2212363 (ADR 0006), then its fixes at
880f4e6. Re-check each against the current code before citing it. Gate history:
[[manage-hotspots]]; general: [[review-hotspots]].

What held up (check it stays so):
- The gate: `oauth.capabilities` returns a value only for one of the four exact scope sets;
  `server.grant_capabilities` turns None or any exception into no capabilities. Mutations that
  failed a test: `send=True` in `cmd_serve` and `cmd_serve_http`, dropping `send` in
  `remote.build_http_app`, `if send or manage` in `build_server`, a non-exact send check, a
  plain sign-in accepting `gmail.send`, `send_draft` without `_id`.
- Only `gmail._send` and `gmail.send_draft` build a `/send` path, and only `_add_send_tools`
  reaches them. Ids pass `_id`, which has no slash.
- Header injection: tool arguments and the original's Subject, Message-ID and References pass
  `_clean_header`. For an attachment's name the stdlib refuses CR, LF and VT by itself
  (`ValueError`), so removing `_clean_header` there passes the suite: an equivalent mutant.
- `get_attachment`: `PART_ID` and `ATTACHMENT_ID` checked, size refused before and after fetch.

Fixed at 880f4e6, each pinned by a test that a mutation failed: the walk into nested
multiparts (`mime._file_parts`), the left-behind refusal in `gmail.forward`, the reply
refusal when default To isn't exactly From, Cc filtered against To (case-folded),
`send_draft`'s From check and its order before the POST, the charset on a text file, the
unknown-charset fallback, the note in the plain part, `reply_to` in summaries, `html.escape`.

Open at 880f4e6 (see whether later commits closed them):
- `_file_parts` yields only a part with a file name, an attachment disposition or a
  `message/*` type. A nameless part with neither (application/pdf, text/calendar in a mixed
  root) was carried as `attachment-N` at 2212363 and is now dropped, and `listed_files` can't
  see it: Gmail's `filename` is empty for it.
- `listed_files` compares names only. Python's `get_filename` returns nothing for an unquoted
  encoded-word name (`filename==?UTF-8?B?..?=`) and strips surrounding spaces, so a name Gmail
  decodes differently makes `forward` refuse a message whose file it did carry. Fails safe.
- `send_draft` passes `metadataHeaders` to `drafts.get`. Gmail's discovery document lists only
  `id`, `format` and `userId` there (read 2026-12-10); whether Gmail ignores or rejects the
  extra parameter can't be told without a token, and the fake accepts anything.
- No test for: a nameless attached message, a nameless part with an attachment disposition,
  `listed_files` stopping at a `message/*` part, duplicate names (Counter against set), the
  forward subject's unfolding, the case-folding in the reply refusal.
- `message/delivery-status` keeps only its first block; a base64 `message/rfc822` isn't decoded.
- `reply_all` without `cc` still copies people the prompt doesn't show; the README and the
  tool description say so, which is the accepted position.

Unverified against real Gmail (plan Stage 7, owner): `gmail.send` listed in the refresh
response, `threadId` on a forward that has no References, the `filename` Gmail gives a
nameless or oddly encoded part, `drafts.get` with `metadataHeaders`, claude.ai's handling of
image and embedded-resource results, Always ask in Research mode and scheduled tasks.

**Why:** sending is the one action that can't be undone, and the only guard on recipients is
the owner's approval of what the prompt shows.
**How to apply:** start any review touching `_add_send_tools`, "Sending mail" in `gmail.py`,
`read_original` or `get_attachment` here. Probing `mime` with hand-written MIME bytes and
mutating a scratch copy (repo `.venv` python, `PYTHONPATH=<copy>/src`) takes about 3 s a run.
To load an old revision's module beside the installed one, use `importlib.util` on the file:
a `sys.path` entry loses to the editable install.

## Formatted forward (reviewed 2026-12-10 at c774d05)

`mime._shown_by` decides a part travels beside the HTML instead of as a file. Probed with
hand-written MIME; re-check before citing:
- Held: headers escaped in `forwarded_html`; a plain note escaped by `text_as_html`; no file
  name or Content-ID reaches the markup; `_pictures` and `_file_parts` don't look inside a
  `message/rfc822`; a 2231 name with CRLF raises `DraftError`; structure is
  mixed(alternative(plain, related(html, pictures)), files).
- Open: `_shown_by` searches the whole markup, so `cid:x` in a comment or in visible text
  (even `acid:x `) turns an image marked `Content-Disposition: attachment` into a picture. It
  still travels, inside multipart/related, but the result's `attachments` list omits it.
- Open: `CID:` in upper case isn't matched, so a nameless picture is dropped and the HTML
  goes out with a broken image; `forward`'s result names no inline pictures.
- stdlib: `add_related(..., filename=...)` writes `Content-Disposition: attachment`, not
  inline; only a nameless picture gets `inline`.
- `_content_id` in `build_raw_message` can't fail from `forward` (`_shown_by` filters first)
  and no test calls it directly: removing it should survive the suite.
