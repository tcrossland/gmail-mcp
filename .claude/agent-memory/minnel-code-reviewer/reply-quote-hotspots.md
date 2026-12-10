---
name: reply-quote-hotspots
description: Weak spots in the quoted reply (mime.quoted_text, quoted_html, gmail._quoting, _send_reply, quote_original), from the light review of b69f8f1 on 2026-12-10
metadata:
  type: project
---

Light review 2026-12-10 at b69f8f1 (branch feat/quoted-reply). Re-check against the current
code before citing. Send gate: [[send-hotspots]]; `read_original` and pictures:
[[forward-hotspots]].

Held, probed with hand-written MIME:
- The attribution line (`mime._attribution`) is escaped in `quoted_html`; a From of
  `"<img ...>"` and a junk Date come out as text. Neither reaches a header.
- Every line of the original's plain text gets `>`, including after VT, FF and U+2028
  (`splitlines` splits on them). 2,000,000 lines quote in 0.2 s; no new pattern.
- `create_draft` still only POSTs `/drafts`; `_send_reply` checks body and To before the raw
  fetch; errors and results pass `call` and `labelled`, so they name the alias.

Found at b69f8f1 and closed by 005d3e0:
- `read_original` reads From through `email.policy.default`, which raises `ValueError` for an
  encoded-word display name that decodes to CR or LF. `forward` always had this; the quoting
  default now brings it to `reply`, `send_message` and `create_draft`, as
  "unexpected error: ValueError" with no pointer to `quote_original` false. `_quoting` now
  refuses it with that pointer. `forward` still reports it as an unexpected error.
- U+2028 in a display name survived into the attribution line of the plain part.
  `_attribution` now collapses whitespace to one line.
- No test sent `send_message` with `quote_original` false through the tool; one does now.
- SECURITY.md didn't say that quoted markup can close its quotation; it does now.

Still open after 005d3e0:
- The original's HTML sits inside `<blockquote>` uncleaned (owner's decision), so
  `</blockquote><p>text</p><blockquote>` puts the author's text outside the quotation in the
  owner's reply. The plain part still marks it `>`. Documented, not prevented.
- `send_message` with `draft_id` ignores `quote_original` without saying so.
- A reply draft whose quote carries a picture is refused by `update_draft` (inline part), not
  rebuilt without the quote as its description suggests for other drafts.
- The reply result has `quoted_original` but no `inline_pictures` list, unlike `forward`.

Owner's decisions, not findings: quoting on by default; HTML uncleaned; over 10 MB refused;
a send needs its own body, a draft may hold the quote alone; `update_draft` drops the quote;
no changelog line before the first release.

**Why:** a reply is signed as the owner's, so text from the original that lands outside the
quotation reads as theirs.
**How to apply:** start any review touching `_quoting`, `_send_reply` or the `quoted_*`
functions here; the probes take about 3 s with the repo's `.venv` python.
