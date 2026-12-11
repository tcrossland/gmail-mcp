---
name: sender-name-hotspots
description: Gmail writes From itself since 84e829b; the answer's `from` is read back by gmail._from_written and shown by mime.sender_shown. Weak spots from the 2026-12-11 review, and what is still unverified against real Gmail
metadata:
  type: project
---

Reviewed 2026-12-11: fix/let-gmail-write-from at 84e829b. Re-check each item against the
current code before citing it. Related: [[send-hotspots]], [[manage-hotspots]],
[[logging-retry-hotspots]].

History, so an old name isn't looked for: the start-up lookup (`server.named`,
`gmail.sender_name`, `gmail.sent_sender_name`, `Session.name`/`with_name`, `mime.own_name`,
`mime.usable_sender_name`, `_from_shown`, `SENT_TO_CHECK`) was removed in 84e829b, after a
device's notifications lent their name to the mailbox. `mime.build_raw_message` takes no
sender and writes no From.

Open at 84e829b (see whether later commits closed them):
- `gmail._from_written` goes through `Session.request`, so the read-back GET gets the full
  retry: three tries, waits of 1 s and 2 s, or up to 8 s each when Google sends Retry-After,
  under the client's 30 s timeout. The mail has gone by then; a client that gives up on the
  call during that wait sees a failed send. No shorter timeout, no single try.
- Surviving mutant: `except GmailError` for `except Exception` in `_from_written` passes all
  663 tests. The only failure the tests make is FakeGoogle's 500 (`written_from = None`). No
  test raises a transport error or returns a payload that isn't a dict, though
  `mime.headers_of` raises AttributeError or TypeError for those.
- A failed read-back is silent: no log line says the name was dropped.
- `mime.sender_shown` shows whatever From Gmail returns: two addresses, another address, a
  direction mark (U+202E) all pass through as text Claude reads. Nothing compares it with
  `session.address`. The old filters went with `usable_sender_name`.
- No test covers update_draft with a failed read-back (create_draft and the send tools have
  one).

`tests/conftest.py` FakeGoogle: any GET whose `metadataHeaders` is exactly `["From"]` is
answered from `written_from` and recorded in `read_back`, not `requests`, so `fake.paths()`
never shows it. A test that needs to see the read-back must look at `read_back`. Only
`_from_written` asks for that header list today (`HEADERS_ONLY` and `REPLY_HEADERS` are
longer); a new caller asking for From alone would be swallowed the same way.

What held up:
- Reverting the fix fails tests: `message["From"] is None` in test_send, test_gmail,
  test_manage, test_mime and test_owner_facts.
- `_from_this_mailbox` (update_draft, send_draft) reads the From Gmail stored, as it did
  before; it takes `Name <address>` and a missing From.
- `reply_recipients` and `reply` read the original's From, not anything the server wrote.
- `sender_shown` never raised for a `str`: an encoded word that decodes to a newline gives
  "", which `_from_written` turns into the bare address.

Unverified against real Gmail (owner only):
- A personal Gmail account (the live check on 2026-12-11 was one Workspace mailbox).
- A mailbox whose default **Send mail as** is another address: whether Gmail then writes
  that address in From. If it does, mail leaves from an address the server never checked,
  and update_draft and send_draft refuse the server's own drafts.
- Whether a name changed in settings shows on the next draft, as docs/tools.md says.
- Whether messages.get can answer 404 straight after messages.send.

**Why:** the send has happened before the read-back starts, so anything that makes the call
look failed invites a second send.
**How to apply:** start any review touching `_from_written`, `sender_shown`, `_sent` or
FakeGoogle's read-back here. Mutate a `git archive` copy in the scratchpad with
`PYTHONPATH=<copy>/src` and the repo's `.venv` python; the whole suite runs in about 6 s.
