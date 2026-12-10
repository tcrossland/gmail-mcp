---
name: sender-name-hotspots
description: Weak spots in the sender's display name read from Gmail's send-as settings at start-up (server.named, gmail.sender_name, mime from_name), from the 2026-12-10 review of f4e36c3
metadata:
  type: project
---

Reviewed 2026-12-10: branch feat/sender-name at f4e36c3. Re-check each against the current
code before citing it. Related: [[send-hotspots]], [[manage-hotspots]], [[mcp-sdk-behaviour]].

What held up (probed with the repo's `.venv` python, Python 3.15 stdlib):
- `Address(name, addr_spec=...)` under `email.policy.SMTP` gave one From header with one
  address, the mailbox's, for 27 hostile names (quotes, backslash, commas, angle brackets,
  group syntax, comments, a ready-made encoded word, 400 characters, long non-ASCII), read
  back with both the policy parser and `email.utils.getaddresses`. `formataddr` is an
  equivalent mutant of it: the suite passes with either.
- `gmail._from_this_mailbox` accepts every one of those headers in the raw form the server
  writes, folded or not.
- `server.named` turns any exception into no name; a list, `sendAs: None`, a `None` entry
  and a non-string name all give "".

Open at f4e36c3 (see whether later commits closed them):
- `gmail.sender_name` filters only `mime.FORBIDDEN_IN_HEADERS`. Other C0 controls, DEL and
  format characters pass and are written raw into From (`Tom\x01C`). Not an injection; what
  Gmail does with such a `raw` is unverified.
- A name that passes at start-up but fails in `build_raw_message` breaks every draft and
  send until restart, where the bare address worked: a lone surrogate (UnicodeEncodeError),
  and an address whose local part has `..` or a trailing dot (`Address` raises
  InvalidHeaderDefect with a name; the unnamed path builds it). The fake Google can't serve a
  surrogate, so that case needs a direct `build_raw_message` test.
- If Gmail returns From decoded, a non-ASCII name holding a comma or `<` reads as two
  addresses in `_from_this_mailbox`, so `update_draft` and `send_message(draft_id)` would
  refuse this server's own drafts. Fails closed. Unverified against real Gmail.
- `dataclasses.replace` drops `_token` (init=False), so start-up makes POST /token twice:
  token, sendAs, token. With Google unreachable the timeout is paid twice.
- Mutants that survived: dropping `from_name` in `update_draft`; narrowing `named`'s
  `except Exception` to `GmailError`.
- Fixtures used the repo owner's real name as the display name (four test files).

Unverified against real Gmail (owner only): what `displayName` holds for a primary address
that never set one, whether `sendAsEmail` matches the profile's address for googlemail.com
or a domain alias, whether Gmail keeps or rewrites the From name on send and on drafts.

**Why:** the name comes from Google, not from a tool argument, but it lands in the one header
the "never another From address" promise rests on, and a bad value costs every compose tool.
**How to apply:** start any review touching `named`, `sender_name` or `from_name` here.
Sixteen mutations of a scratch copy took about a minute in all.
