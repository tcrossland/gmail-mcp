---
name: send-as-hotspots
description: Weak spots in gmail-mcp's from_address / "Send mail as" code (ADR 0007), from the light 2026-12-11 review of feat/send-as-addresses at 25d8c2c
metadata:
  type: project
---

Reviewed 2026-12-11, a light pass, branch feat/send-as-addresses at 25d8c2c (ADR 0007). No
mutation run was made. Re-check each against the current code before citing it. Related:
[[send-hotspots]], [[sender-name-hotspots]].

What held up under probes (repo `.venv` python, importing `gmail_mcp` directly):
- The caller's `from_address` never reaches a header. `gmail.sender_for` only compares it,
  casefolded, and the header is built from the matching entry Gmail listed. So what
  `PLAIN_ADDRESS` lets through (NUL, DEL, zero-width and direction marks, U+2028) only ends
  up echoed in the refusal text.
- Every write path resolves the sender before its POST or PUT: `create_draft`,
  `update_draft`, `send_message` (both branches), `reply`, `forward`, `send_draft`.
- Values from Gmail's settings: a display name goes through `headerregistry.Address`, which
  encodes or quotes it (a name holding `<x@evil.com>` stays a name); CR, LF and controls are
  refused by `_clean_header`; a reply-to holding two addresses or a control raises
  `DraftError` before the write.
- `draft_sender` under Python 3.15's strict `getaddresses`: `"b@x" <evil@y>`,
  `b@x <evil@y>`, two addresses, an empty From and a pending entry all give None. Group
  syntax around one own address is accepted.
- `reply_sender`: To naming a pending entry, two own addresses, or From mixing an own and a
  foreign address all fall to the default.

Open at 25d8c2c, re-checked at dc0d0c5 (the first, second and fourth are still open,
the first by decision, now documented):
- The primary, when it is not the default, is written as From with its entry's
  `displayName`. The plan's facts say that name is empty when it comes from the Google
  account, so such mail goes out as a bare address. Left as a limit at dc0d0c5: docs/tools.md
  "The sender's name" states it and a test pins it.
- A send-as address with a non-ASCII local part or domain raises `HeaderWriteError` at
  `as_bytes` (policy SMTP, utf8 off). `server.call` turns it into "unexpected error", with
  the alias, and nothing is written. Recipients behave the same, so it predates this.
- Closed by dc0d0c5: `update_draft` now compares the Reply-To as a string (unfolded,
  stripped, casefolded) with the entry's `reply_to`, and refuses an empty one. Probed
  2026-12-11: a bare address round-trips through `build_raw_message`, folded or not, up to
  143 characters. It no longer matches when Gmail hands the header back in another form
  (`<a@b>`, a name added) or when `replyToAddress` holds a non-ASCII name or doubled inner
  spaces; each ends in a refusal, never a lost header. Whether Gmail rewrites a stored
  Reply-To (say after the owner edits the draft in Gmail) is unverified.
- `_from_written` falls back to the address the server meant. If Gmail rewrote From (entry
  removed between list and write) and the read-back also failed, the answer names the
  wrong address.
- Closed by dc0d0c5: `send_from` catches `Exception`; `check_from_address` refuses a
  non-printable character.

Docs review 2026-12-11, docs/send-as-first-run at e62c2e0 (Stage 6 results):
- `gmail._entry` reads no `smtpMsa`, so an entry at another provider is listed as usable.
  One real send from such an entry bounced with `550 5.7.26`. Gmail's help says third-party
  **Send mail as** ends January 2027 (plan "Out of scope", ADR 0007), which bears on any
  backlog work for these entries.
- When docs explain a bounce, check the cause against the plan's Deviations: the route
  (Google's servers or a relay) and the SPF/DMARC mechanism were inferred from the refusal
  text, not read from headers. Return-Path is the mailbox's own address, so the From
  domain's SPF record is not what a recipient's SPF check reads.

**Why:** Gmail rewrites a From it won't use to the primary with no error, so the server's
own check is the only refusal.
**How to apply:** start a review of `Sender`, `settled`, `sender_for`, `reply_sender`,
`draft_sender`, `_written_by` or `mime._sender_header` here.
