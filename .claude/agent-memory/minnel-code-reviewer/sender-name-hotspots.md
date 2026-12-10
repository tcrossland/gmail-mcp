---
name: sender-name-hotspots
description: Weak spots in the sender's display name found at start-up (server.named, gmail.sender_name, gmail.sent_sender_name, mime.own_name, mime.usable_sender_name), from the 2026-12-10 reviews of f4e36c3, 8207bdc, 41d9210 and 0dbe0df
metadata:
  type: project
---

Reviewed 2026-12-10: feat/sender-name at f4e36c3, then feat/sender-name-from-sent at 8207bdc.
Re-check each against the current code before citing it. Related: [[send-hotspots]],
[[manage-hotspots]], [[mcp-sdk-behaviour]].

What held up (probed with the repo's `.venv` python, Python 3.15 stdlib):
- `Address(name, addr_spec=...)` under `email.policy.SMTP` gives one From header with one
  address, the mailbox's, for hostile names (quotes, backslash, commas, angle brackets, group
  syntax, a ready-made encoded word, 5000 characters, long non-ASCII). `formataddr` is an
  equivalent mutant.
- `mime.own_name` (8207bdc), 60 hostile From values: every name it returned built a message
  with one From, one address, no extra header, and `gmail._from_this_mailbox` accepted both
  the raw and the decoded form. Encoded words that decode to CR/LF, NUL, U+2028 or a lone
  surrogate give "". Two addresses, a group of two, a trailing second angle-addr, an unquoted
  comma and a wrong address give "". It never raised for a `str`.
- Until 6315eeb `session.name` was used only as `from_name`. Since 6315eeb (reviewed
  2026-12-11) `gmail._from_shown` puts it in the `from` of create_draft, update_draft and
  `_sent`, so the name is now text Claude reads; `usable_sender_name` is the only filter
  (format characters such as U+200B pass).
- `_from_shown` at 6315eeb used `email.utils.formataddr`: same text as the From header for
  ASCII names (quotes, commas, backslash, angle brackets), but an RFC 2047 encoded word
  (`=?utf-8?b?...?=`) for any non-ASCII name, where `str(Address(name, addr_spec=...))`
  gives the readable form. Its tests had ASCII names only. Check whether this was fixed.

Open at 8207bdc (see whether later commits closed them):
- `own_name` gives "" for a folded From: `header_factory` raises ValueError on CR or LF and
  the `except` swallows it. The server's own From folds once the name passes about 60
  characters or is long non-ASCII. Whether Gmail's API returns header values folded is
  unverified; the rest of gmail.py runs them through `_unfold`.
- `own_name` raises AttributeError for a non-string header value (None, int): the indexing
  sits outside its `try`. `server.named` catches it, at the cost of the whole sent-mail source.
- Format characters (Cf: U+202E, U+200B) pass `usable_sender_name`. Display only.
- The README's "A changed name shows after a restart" doesn't hold for the sent-mail source:
  the name is whatever the newest named sent message carries, including this server's own
  sends under the old name.

Reviewed 2026-12-10, 41d9210 (`SENT_TO_CHECK` 10 to 50):
- Closed by then: a failed message read (`GmailError`) is passed over, not the end of the loop.
- The worst case is not 50 timeouts. `sent_sender_name` catches `GmailError` only, so a
  network error or timeout leaves the loop and `server.named` gives up on the name. The slow
  case is 50 reads that each answer: one list plus 50 sequential metadata GETs.
- The name is not kept between starts, and `cloudrun.py` deploys with `--min-instances=0`,
  so a mailbox with no name in the window pays the full walk on every cold start, before the
  port opens (`named` runs ahead of `build_http_app` in `cli.py`). Unmeasured.

Reviewed 2026-12-10, 0dbe0df (`_written_by_gmail`: a sent message counts only when its
Message-ID ends `@mail.gmail.com>`):
- Held: httpx2 sends the list as repeated `metadataHeaders=` keys, the form `HEADERS_ONLY`
  and `read_original` already use; `mime.headers_of` lower-cases names, so `Message-Id`
  reads too; the server sets no Message-ID of its own, so its API sends get Gmail's.
- A non-string Message-ID value raises AttributeError out of the loop; `server.named` then
  drops the name without trying further (same shape as the `own_name` item above).
- Surviving mutant: `"@mail.gmail.com>" in id` for the `endswith`. No test has text after
  the Gmail form.
- Owner-only: the Message-ID premise itself, and that mail sent as the mailbox from a
  desktop client over SMTP (the owner's own name) no longer counts.

Unverified against real Gmail (owner only): whether a message someone else sends with the
mailbox's address in From can carry the SENT label; whether `messages.list` with
`labelIds=SENT` is newest first; whether Gmail keeps or rewrites the From name on an API send
and on drafts; whether `sendAsEmail` matches the profile's address for googlemail.com.

**Why:** the name comes from Google, not from a tool argument, but it lands in the one header
the "never another From address" promise rests on, and a bad value costs every compose tool.
**How to apply:** start any review touching `named`, `sender_name`, `sent_sender_name`,
`own_name` or `from_name` here. Mutate a `git archive` copy in the scratchpad and run
test_gmail, test_server and test_mime only.
