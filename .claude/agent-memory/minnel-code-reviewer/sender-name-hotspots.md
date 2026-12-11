---
name: sender-name-hotspots
description: Gmail writes From itself since 84e829b; the answer's `from` is read back by gmail._from_written and shown by mime.sender_shown. Weak spots from the 2026-12-11 review, and what is still unverified against real Gmail
metadata:
  type: project
---

Reviewed 2026-12-11: fix/let-gmail-write-from at 84e829b, then dfc96cb. Re-check each item against the
current code before citing it. Related: [[send-hotspots]], [[manage-hotspots]],
[[logging-retry-hotspots]].

History, so an old name isn't looked for: the start-up lookup (`server.named`,
`gmail.sender_name`, `gmail.sent_sender_name`, `Session.name`/`with_name`, `mime.own_name`,
`mime.usable_sender_name`, `_from_shown`, `SENT_TO_CHECK`) was removed in 84e829b, after a
device's notifications lent their name to the mailbox. `mime.build_raw_message` takes no
sender and writes no From.

Closed by dfc96cb (re-reviewed 2026-12-11): the read-back is one try (`once=True` on
`Session.request`) with `timeout=FROM_READ_SECONDS`, a failure logs a warning with the alias
and the error's type, and `conftest.FAILED_FROM_READS` (500, ConnectError, malformed
payloads) runs against the send tools, create_draft and update_draft. The author's mutants
`except GmailError` and dropping `once=True` now fail.

Open at dfc96cb (see whether later commits closed them):
- The 5 s is httpx's per-phase timeout (connect, read, write, pool each), not a deadline for
  the whole read; "at most five seconds" in the docstring overstates it.
- `session.request` fetches an access token inside the same `try`, on the client's 30 s
  timeout. It only matters if the token expires between the send and the read.
- `mime.sender_shown` shows whatever From Gmail returns: two addresses, another address, a
  direction mark (U+202E) all pass through as text Claude reads. Nothing compares it with
  `session.address`. The old filters went with `usable_sender_name`.

`tests/conftest.py` FakeGoogle: any GET whose `metadataHeaders` is exactly `["From"]` and whose path starts `/messages/` is
answered from `written_from` and recorded in `read_back`, not `requests`, so `fake.paths()`
never shows it. A test that needs to see the read-back must look at `read_back`. Only
`_from_written` asks for that header list today (`REPLY_HEADERS` is longer); a new caller asking for From alone would be swallowed the same way.

What held up:
- Reverting the fix fails tests: `message["From"] is None` in test_send, test_gmail,
  test_manage, test_mime and test_owner_facts.
- `_from_this_mailbox` (update_draft, send_draft) reads the From Gmail stored, as it did
  before; it takes `Name <address>` and a missing From.
- `reply_recipients` and `reply` read the original's From, not anything the server wrote.
- `sender_shown` never raised for a `str`: an encoded word that decodes to a newline gives
  "", which `_from_written` turns into the bare address.
- Since 9918757 `_from_written` returns a dict, spread into the answer: `{"from": ...}`, or
  the address meant plus `from_unconfirmed: True` when the read fails or shows nothing.
  All three callers (create_draft, update_draft, `_sent`) were updated (checked 2026-12-11).
  The tool descriptions in server.py don't mention the field; docs/tools.md does.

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
