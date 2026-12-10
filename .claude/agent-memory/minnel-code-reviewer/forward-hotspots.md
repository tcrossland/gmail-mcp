---
name: forward-hotspots
description: Weak spots in the formatted forward (mime._shown_by, _POINTS_AT, inline pictures, forward result lists), from the 2026-12-10 reviews at c774d05 and 96d5c5d
metadata:
  type: project
---

Split from [[send-hotspots]]; start there for the send gate and the file walk.

## Formatted forward (reviewed 2026-12-10 at c774d05)

`mime._shown_by` decides a part travels beside the HTML instead of as a file. Probed with
hand-written MIME; re-check before citing:
- Held: headers escaped in `forwarded_html`; a plain note escaped by `text_as_html`; no file
  name or Content-ID reaches the markup; `_pictures` and `_file_parts` don't look inside a
  `message/rfc822`; a 2231 name with CRLF raises `DraftError`; structure is
  mixed(alternative(plain, related(html, pictures)), files).
- stdlib: `add_related(..., filename=...)` writes `Content-Disposition: attachment` unless
  `disposition="inline"` is passed; with it, a named picture gets `inline; filename=...`.

Re-reviewed 2026-12-10 at 96d5c5d (`_POINTS_AT`, `inline_pictures` in `forward`'s result):
- Closed: a comment, plain `cid:x` text or another attribute no longer makes a picture; `CID:`
  matches; every part `_shown_by` accepts is named in `inline_pictures`, every other file in
  `attachments`. Visible text `src=cid:x ` and `data-src=` still count, but are reported.
- Open at 96d5c5d: `_POINTS_AT` has `\s*["']?\s*` twice (after `=` and after `url(`). Two
  whitespace runs either side of an optional quote backtrack quadratically: `src=` plus 20,000
  spaces took 1.4 s a search, and `read_original` searches at least twice per image part with
  a Content-ID. `(?:["']\s*)?` in place of `["']?\s*` matched the same 18 probe strings in
  under 1 ms. Time any change to this pattern with `<img src=` + spaces and `url(` + spaces.
- Not matched, so a nameless picture is dropped and a named one goes as a file:
  `url(&quot;cid:x&quot;)` inside a double-quoted style, `cid&#58;x`, a percent-encoded id
  (`cid:x%40y`, the RFC 2392 form), `srcset`, `poster`, `<object data>`. Fails towards
  reporting a file, never towards hiding one.
- Owner's decisions, not findings: an attachment-marked image the HTML points at is a picture
  (reported); a nameless, unreferenced cid image is left out; a commented-out `<img>` counts.
