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

Open at 3441e67 (see whether later commits closed them):
- `text_as_html` is `html.escape` plus `<br>`: HTML collapses runs of spaces, leading
  indentation and tabs. Before, a recipient of a plain message saw them; now their client
  shows the HTML part. Its docstring claims "the same characters".
- An empty body gets no HTML part (`if body and not html_body`): an empty or
  attachments-only draft still opens in Gmail's plain-text mode. Docs say "every".
- A plain reply to a plain original, and a plain forward of one, show `> ` lines and header
  lines as escaped text with `<br>`, not `quoted_html`'s blockquote or `forwarded_html`'s
  `<pre>`: the `if html_body or original.html` branch in `gmail._quoting` and
  `gmail.forward` now chooses between two HTML layouts, not between HTML and none.
- ADR 0005's Consequences and `is_text_only`'s docstring still say "plain text" rebuild.

Unverified against real Gmail (owner, needs a deploy): that the compose window keeps the
HTML part through an edit and the sent mail is not wrapped; what Gmail's compose does with
`white-space: pre-wrap` or `&nbsp;` if either is used to keep spaces.

**Why:** the change alters what every draft and sent message holds, and the recipient's view
of plain mail moved from the text part to generated HTML.
**How to apply:** start here for any review touching `text_as_html`, `build_raw_message`'s
body handling or `mime.signed`. A probe that builds a message and decodes it with the repo's
`.venv/bin/python` takes about a second.
