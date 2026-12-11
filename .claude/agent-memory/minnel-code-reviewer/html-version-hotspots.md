---
name: html-version-hotspots
description: Every built message carries an HTML version since 3441e67 (text_as_html when no html_body); what the 2026-12-11 review probed and left open
metadata:
  type: project
---

Reviewed 2026-12-11: branch fix/html-version-for-plain-text at 3441e67. Re-check against the
current code before citing. Related: [[send-hotspots]], [[reply-quote-hotspots]],
[[forward-hotspots]].

What the change is: `mime.build_raw_message` builds an HTML part with `text_as_html(body)`
when the caller gives no `html_body`, so Gmail opens the draft as rich text and does not
hard-wrap at about 70 characters on send. Inline pictures go only with a caller's own HTML.

Held up under a probe:
- `mime.is_text_only` accepts the server's own multipart/alternative, so `update_draft`
  still takes a draft this server made.
- Reads prefer the plain part (`read_original`, `body_text`), so read-backs are unchanged.
- A 2,000-character line goes quoted-printable in both parts; no raw line over 78.

Closed by dd4e601 (re-reviewed 2026-12-11): `text_as_html` writes line-leading spaces and
the extra spaces of a run as `&nbsp;`, a tab as four spaces; `build_raw_message` always adds
the HTML alternative, empty body included; `gmail._quoting` and `gmail.forward` always call
`quoted_html` / `forwarded_html`; the "plain text rebuild" wording is gone.

Probed at dd4e601 and held:
- `html_to_text(text_as_html(t))` collapses the `&nbsp;` runs to one space and drops
  indentation, but nothing reads a built message back through it: `read_original` and
  `body_text` take the plain part first. `has_content` is false for a spaces-only body.
- `read_original` gives `inline` only for pictures the original's HTML shows, so the now
  unconditional HTML on a plain reply or forward attaches no stray related part.
- An empty body gives multipart/alternative with two empty parts; `_sendable` runs on the
  caller's arguments before the build, so it is unaffected.
- CRLF input leaves `\r` before each `<br>` (whitespace in HTML); `^ +` still matches the
  next line's indentation.

Still open: a recipient who copies indented code from the HTML view may get U+00A0, by mail
program; a tab is four spaces, not a tab stop, so tab-aligned columns shift.

Unverified against real Gmail (owner, needs a deploy): that the compose window keeps the
HTML part through an edit and the sent mail is not wrapped; whether Gmail's compose, when it
rewrites the plain part after an edit, writes the `&nbsp;` as U+00A0 or as spaces (it
decides what `get_message` and `update_draft` then read).

**Why:** the change alters what every draft and sent message holds, and the recipient's view
of plain mail moved from the text part to generated HTML.
**How to apply:** start here for any review touching `text_as_html`, `build_raw_message`'s
body handling or `mime.signed`. A probe that builds a message and decodes it with the repo's
`.venv/bin/python` takes about a second.
