---
name: sender-name-hotspots
description: Weak spots in the sender's display name found at start-up (server.named, gmail.sender_name, gmail.sent_sender_name, mime.own_name, mime.usable_sender_name), from the 2026-12-10 reviews of f4e36c3 and 8207bdc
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
- Closed since f4e36c3: `usable_sender_name` now rejects Cc/Cs/Zl/Zp and anything the header
  can't be built with; `Session.with_name` keeps the token, so no doubled refresh.
- `session.name` is used only as `from_name` (three call sites in gmail.py); it reaches no
  tool result, so a hostile name is not text Claude reads.

Open at 8207bdc (see whether later commits closed them):
- `own_name` gives "" for a folded From: `header_factory` raises ValueError on CR or LF and
  the `except` swallows it. The server's own From folds once the name passes about 60
  characters or is long non-ASCII. Whether Gmail's API returns header values folded is
  unverified; the rest of gmail.py runs them through `_unfold`.
- `own_name` raises AttributeError for a non-string header value (None, int): the indexing
  sits outside its `try`. `server.named` catches it, at the cost of the whole sent-mail source.
- One failed message read (a 404 for a message deleted since the listing) ends the loop.
- Format characters (Cf: U+202E, U+200B) pass `usable_sender_name`. Display only.
- The README's "A changed name shows after a restart" doesn't hold for the sent-mail source:
  the name is whatever the newest named sent message carries, including this server's own
  sends under the old name.
- Start-up with Google unreachable: three failed token refreshes in a row (settings, sent
  mail, grant), each up to the client's 30 s timeout, where f99ddc2 paid two.
- Mutants that survived at 8207bdc (17 tried, about 10 s): dropping `.strip()` in `own_name`;
  narrowing `own_name`'s `except Exception`. Earlier: dropping `from_name` in `update_draft`.
- Fixtures: a real display name once used in `tests/test_mime.py` is gone (checked
  2026-12-10); `tests/test_gmail.py` keeps short "Tom..." strings for control-character cases.

Reviewed 2026-12-10, 41d9210 (`SENT_TO_CHECK` 10 to 50):
- Closed by then: a failed message read (`GmailError`) is passed over, not the end of the loop.
- The worst case is not 50 timeouts. `sent_sender_name` catches `GmailError` only, so a
  network error or timeout leaves the loop and `server.named` gives up on the name. The slow
  case is 50 reads that each answer: one list plus 50 sequential metadata GETs.
- The name is not kept between starts, and `cloudrun.py` deploys with `--min-instances=0`,
  so a mailbox with no name in the window pays the full walk on every cold start, before the
  port opens (`named` runs ahead of `build_http_app` in `cli.py`). Unmeasured.
- A found name mends itself: later sends carry it, so the next start stops at the first read.

Unverified against real Gmail (owner only): whether a message someone else sends with the
mailbox's address in From can carry the SENT label; whether `messages.list` with
`labelIds=SENT` is newest first; whether Gmail keeps or rewrites the From name on an API send
and on drafts; whether `sendAsEmail` matches the profile's address for googlemail.com.

**Why:** the name comes from Google, not from a tool argument, but it lands in the one header
the "never another From address" promise rests on, and a bad value costs every compose tool.
**How to apply:** start any review touching `named`, `sender_name`, `sent_sender_name`,
`own_name` or `from_name` here. Mutate a `git archive` copy in the scratchpad and run
test_gmail, test_server and test_mime only.
