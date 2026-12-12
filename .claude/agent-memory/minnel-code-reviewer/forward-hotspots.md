---
name: forward-hotspots
description: Weak spots in the formatted forward (mime._shown_by, _POINTS_AT, inline pictures, forward result lists) and inline pictures in new mail (check_pictures), from reviews 2026-12-10 to 2026-12-12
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
- Was open at 96d5c5d, closed by 3e52071: `\s*["']?\s*` backtracked quadratically (20,000
  spaces, 1.4 s a search). Time any change to this pattern with `<img src=` + spaces and
  `url(` + spaces.
- Not matched, so a nameless picture is dropped and a named one goes as a file:
  `&#x27;`/`&#34;` quotes, `cid&#58;x`, a percent-encoded id
  (`cid:x%40y`, the RFC 2392 form), `srcset`, `poster`, `<object data>`. Fails towards
  reporting a file, never towards hiding one.
- Owner's decisions, not findings: an attachment-marked image the HTML points at is a picture
  (reported); a nameless, unreferenced cid image is left out; a commented-out `<img>` counts.

Re-reviewed 2026-12-10 at 3e52071 (`_QUOTE`, `&` in `_shown_by`'s boundary lookahead):
- Timing closed: 20 hostile shapes of 200,000 units (mixed whitespace kinds, repeated `src=`,
  `url( '`, `&quot;`, near-miss ids) each took under 0.13 s. The timing test has about 200x
  headroom under its 1 s limit; the old pattern would take minutes, with no pytest timeout.
- Closed by 945db25 (the lookahead now ends an id on a quote entity, not on any `&`). As
  found: bare `&` in the lookahead ended an id, and `CONTENT_ID` allows `&` inside one. With
  parts `<a>` and `<a&b>`, `src=cid:a&b ` makes both pictures, against the comment "the whole
  id, not the start of a longer one". Reported in `inline_pictures`, and the sender could
  point at `a` anyway, so nothing is hidden. Narrower: `&quot;|&\#39;` in the lookahead (it
  sits outside the `(?i:)` group, so mind case).
- `src=&quot;cid:x&quot;` in text or an unquoted attribute counts too; reported.

## Inline pictures in new mail (reviewed 2026-12-12 at 06fbb99, re-run at fa6b860)

`inline: true` on a new attachment: Content-ID `attN`. Since fa6b860 the html_body checks
(needs html_body, shows `cid:attN` via `mime.shows_picture`) are in `gmail._check_shown`,
called by `_attached(session, specs, html_body)` before any file is fetched;
`check_pictures` keeps only the image-type and quoted-clash checks. Re-check before citing:
- Held: all three `_attached` callers (create_draft, send_message new, `_send_reply`) pass
  the caller's html_body before `_signed` and `_quoting`, so neither a signature nor the
  quoted markup satisfies the check; clash test is casefold; `_within_limit(
  attached.everything, ...)` counts new pictures; update_draft's `is_text_only` refuses any
  image part.
- Closed at fa6b860: the two surviving mutants from 06fbb99 (pictures left out of the shared
  limit; create_draft's quoting path dropping pictures) now fail tests, per the author.
- A new `_attached` caller must pass the pre-signature html_body: nothing enforces it.
- Unverified live: Gmail keeping `att0` as the Content-ID, and the built-in connector's form.
