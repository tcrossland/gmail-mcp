# Plan: links, signatures, larger downloads and new attachments

**Status:** done (2026-12-10)

## Goal

Close the four remaining gaps against the built-in Gmail connector: a link from each result
to its page in Gmail, the mailbox's Gmail signature on outgoing mail, attachment downloads up
to 12 MB, and files attached to new mail and drafts.

## Out of scope

- Inline pictures in new mail, and files added to a forward (it carries the original's).
- Changing a draft that has files: `update_draft` still refuses one.
- A check on who mail goes to. That item stays parked.

## Facts checked (2026-12-10)

- The built-in connector's `list_drafts` returns a draft's link as
  `https://mail.google.com/mail/?authuser=<address>#all?compose=thread-f:<n>%2Bmsg-a:<draft id>`,
  where `<n>` is the thread id read as a hexadecimal number and written in decimal (one draft
  compared). It returned no link for a thread in the views tried, so the thread form used
  here, `…?authuser=<address>#all/<thread id>`, is untested until the owner opens one.
- The built-in connector downloads attachments up to 12 MB and takes new attachments as
  `{filename, mimeType, content}` with `content` in base64, 25 MB together.
- Not known: what claude.ai does with a 12 MB file from a custom connector, whether it can
  hand a custom connector a file's bytes without the model writing them out, and whether
  Gmail returns a signature for a primary address whose name comes from the Google account.

## Decisions

- Links are added in one place, to every result that names a thread or a draft, as
  `view_url`. A message inside a thread result gets none of its own.
- `include_signature`, off by default as in the built-in connector, on `create_draft`,
  `update_draft`, `send_message`, `reply` and `forward`. The signature is read from the
  send-as settings on each call that asks, and goes after the new text and before a quoted
  or forwarded original. A mailbox with no signature sends without one and the result says so.
- New attachments on `create_draft`, `send_message` and `reply`. Each is either base64
  `content` with a `filename`, or a `message_id` and `part_id` naming a file already in this
  mailbox, which the server fetches itself. Twenty files and 10 MB together, the limit a
  forward already has.
- No new scope and no new tool, so no invariant changes.

---

## Stage 1 — Link results to Gmail   [done]
- [x] `view_url` on every result naming a thread or a draft — files: `gmail.py`, `server.py`
- Acceptance: tests show the link on reads, searches, drafts and sends, and none inside a
  thread's messages. A sent draft links to its thread.

## Stage 2 — Gmail signature   [done]
- [x] `include_signature` on the five tools — files: `gmail.py`, `mime.py`, `server.py`
- Acceptance: tests show the signature after the text and before a quote, in both versions,
  and a mailbox without one reported as such.

## Stage 3 — Downloads up to 12 MB   [done]
- [x] Raise `MAX_ATTACHMENT_BYTES` — files: `gmail.py`, `server.py`
- Acceptance: a file just under 12 MB comes back and one just over is refused.

## Stage 4 — New attachments   [done]
- [x] `attachments` on `create_draft`, `send_message` and `reply` — files: `gmail.py`,
  `server.py`
- Acceptance: tests show both kinds of attachment byte for byte, and each limit refused
  before anything is sent.

## Stage 5 — Docs, review and the owner's checks   [done]
- [x] README, SECURITY.md, backlog
- [x] `minnel:code-reviewer` on the branch diff
- [x] Owner, after a redeploy: open a thread link, a draft link and the link of a thread in
  Trash; send with `include_signature` from each mailbox; download a file between 5 and
  12 MB; attach a file from a chat upload, and one from another message; send a reply that
  quotes a large original and carries files near 10 MB.

## Deviations and decisions
- 2026-12-10, Stage 4 — the attachment argument is a pydantic model, so its `content` field
  can be marked `format: byte` as the built-in connector's is. pydantic was already installed
  as a dependency of `mcp`; it is now named in `pyproject.toml` at the locked version, 2.14.4
  (MIT, read from its package metadata).
- 2026-12-10, Stage 4 — a `message/*` or `multipart/*` type on a new attachment is sent as
  `application/octet-stream`, as a forward does with a type it can't write back.
- 2026-12-10, Stage 5 — checks run before the review, on afba4bc: `uv sync --locked` ok;
  `uv run pytest` 579 passed; `uv run ruff check .` all checks passed; `uv run ruff format
  --check .` 57 files already formatted. Each stage's new tests were shown failing with `src`
  reverted: 7 of 7 (links), 10 of 13 (signature), 22 of 22 (attachments).
- 2026-12-10, Stage 5 — the review of 331a1bc found no Critical and four Warnings, all
  fixed: a sent draft's result linked to the draft Gmail had just removed; over HTTP the
  library's 4 MiB request limit refused base64 attachments past about 3 MB, so the limit is
  now 16 MiB, still checked after the bearer token; three wiring slips would have passed the
  suite, now covered; and ADR 0006 still listed attachments and signatures as not offered.
  From its suggestions: a text file from the mailbox keeps its charset, an attachment's name
  can't hold control characters or direction marks, base64 may hold line breaks, empty
  content is refused, and an unknown attachment field is refused. Left as they are: cheap
  refusals that come after a fetch, and no combined limit on files plus a quoted original.
- 2026-12-10, Stage 5 — checks on bf89284: `uv sync --locked` ok; `uv run pytest` 600
  passed; `uv run ruff check .` and `uv run ruff format --check .` clean. The re-review of
  bf89284 found no Critical and one Warning: a call carrying a 10 MB file peaks at about
  107 MB of memory, and a deployed service runs at Cloud Run's defaults of 512 MiB and 80
  requests an instance, so a few such calls at once could end the instance mid-send.
- 2026-12-10, Stage 5 — the owner chose `--concurrency=4` on deploy for the memory Warning:
  four such calls fit in 512 MiB, at no extra cost.
- 2026-12-10, Stage 5 — checks run against both redeployed services. Passed: every result
  carries `view_url`; a draft took a file from another message; a reply draft quoted a
  4.6 MB original and carried 8.9 MB of files; claude.ai downloaded a 5.8 MB PDF and read
  it (a 3.7 MB picture came back inline). A draft made with `include_signature` reported
  `signature_included: false` in both mailboxes, so either neither has a signature set or
  Gmail returns none for these addresses. Still the owner's: opening the links, the
  signature, a file from a chat upload, and the same calls as sends rather than drafts.
- 2026-12-10, Stage 5 — the signature check passed in one mailbox once its owner chose a
  signature under "For new emails use": the draft came back with `signature_included: true`
  and the signature after a `-- ` line. A signature saved but not chosen there isn't
  returned by Gmail, which the README now says.
- 2026-12-10, Stage 5 — the send check passed: one mailbox sent the other a message
  carrying 6.5 MB of files, and `reply` answered it with `quote_original` and
  `include_signature`. The sent reply's HTML holds the new text, the signature with its
  bold kept, then the attribution line and the original in a blockquote.
- 2026-12-10, Stage 5 — the chat-upload check failed, as a limit of the route and not a
  fault in the code: claude.ai gives a custom connector no way to take an uploaded file's
  bytes, so the model has to write the base64 out in the call. It refused a 1.1 MB picture
  outright, and for a 34 KB one (45,352 characters) the call overran the model's output
  limit and no draft was made. A file already in the mailbox is the route that works.
- 2026-12-10, Stage 5 — closed by the owner with two checks met in a narrower form than
  written: the signature was seen in one mailbox only, and the reply near 10 MB of files
  was made as a draft while the sent reply carried none.
