---
name: read-forms-hotspots
description: get_message/get_thread `format` argument (headers, html) - what the light review of 2d9045e checked and the gaps it left
metadata:
  type: project
---

Light review 2026-12-10 of 2d9045e (`feat/read-forms`). Re-check against the current code.

Decided by the owner, not to reopen: no html form on `get_thread`; the 100,000 cut
(`mime.MAX_HTML_CHARS`); HTML handed to the model uncleaned, with a warning in the tool
description; no changelog line (Unreleased lists only what a first release adds, although
`docs/backlog.md`'s header said otherwise until fd16205 brought it into line).

Held at 2d9045e:
- Both forms go through `server.call` and `labelled`, so the alias invariant holds.
- "headers" sends `gmail.HEADERS_ONLY` (format=metadata), which `gmail.readonly` allows; no new
  scope. `_fetch_each` sends the same params as before.
- `Literal` on the tool refuses a bad value before any request; `gmail._form` checks again.

Gaps found (Note level); the first and third were closed by 870711c:
- `mime.body_html` joined HTML parts with "\n" before testing for emptiness, so two or more
  HTML parts that all decoded to "" gave markup "\n", which skipped the text fallback.
  It now drops empty parts before joining, as `body_text` does.
- `gmail.HEADERS_ONLY` is a module-level mutable dict shared by `_fetch_each`'s worker threads.
  Safe while `Session.request` only passes it to httpx; check if anything starts editing params.
- Tests didn't pin the default limit at the tool level; one now does. The thread "headers"
  test still doesn't assert `mailbox`.

**Why:** the html form returns what `html_to_text` used to strip (comments, hidden elements,
script), so the tool description's warning is the only guard.
**How to apply:** when `body_html`, `_form` or the tool descriptions change, check the warning
is still in `get_message`'s docstring and that the README rows match the forms each tool takes.
