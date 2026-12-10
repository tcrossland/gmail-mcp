# Plan: the eight low-effort backlog items

**Status:** in progress — Stage 4 of 4

## Goal

Ship the eight backlog items tagged effort L: one new tool for a mailbox signed in with
`--manage`, and seven small fixes to the tools that write mail.

## Out of scope

- A thread form of the new label tool. `label_thread` and `unlabel_thread` stay as they are.
- Any new scope or opt-in. Nothing here changes an invariant.
- Items tagged effort M or H: inline pictures in new mail, mail filters, sensitivity labels.

## Decisions

- `update_message_labels(message_id, add_label_ids, remove_label_ids)` makes one
  `messages.modify` call. It needs at least one id across the two lists, refuses an id given
  in both, and refuses `TRASH` and `SPAM` as the other label tools do. It is annotated
  destructive, since removing `INBOX` archives.
- The joint limit counts what the message will carry: the new files, the pictures the
  quoted original shows, and both versions of the text. Over 10 MB together is refused with
  the two ways out: `quote_original` false, or fewer files.
- Addresses, subject and a reply's message id are checked before any file or signature is
  fetched. The checks are the ones the message builder already makes, run earlier.
- `quote_original` on `send_message` becomes unset by default, so the tool can tell a value
  that was given. Unset still quotes. Given with `draft_id`, it is refused like every other
  field.
- A reply or reply draft that quotes lists `inline_pictures` in its result, empty when the
  original showed none, as a forward does.
- An attachment name of the form `=?charset?b?…?=` is refused whether it was given in the
  call or read from the mailbox, with the same way out: give another in `filename`.

## Stage 1 — The new tool   [done]
- [x] `update_message_labels`, with tests and the tool-list docs

## Stage 2 — Fixes to writing mail   [done]
- [x] One limit on a reply's files and its quoted original together
- [x] Refuse a bad address, subject or reply id before fetching
- [x] Say why a forward of a message with an unreadable From fails
- [x] Refuse an attachment name written as an encoded word
- [x] Refuse `quote_original` given with a `draft_id`
- [x] List the pictures a reply carried in its result

## Stage 3 — Tidy   [done]
- [x] One charset reader in `mime.py`

## Stage 4 — Docs, checks and review   [current]
- [x] README, SECURITY.md, changelog and backlog
- [x] `minnel:code-reviewer` on the branch diff

## Deviations and decisions
- 2026-12-10, Stage 2 — the address and subject checks also run in `forward` and
  `update_draft`, before the signature is read, since they cost nothing there.
- 2026-12-10, Stage 3 — a body whose charset name a header couldn't carry is now decoded
  as UTF-8 without trying the name first. Python does know a few such names, `iso 8859-1`
  with a space among them, but they are rare in mail.
- 2026-12-10, Stage 4 — no changelog line beyond the tool count: each fix refines a
  capability Unreleased already lists.
- 2026-12-10, Stage 4 — checks before the review, on the commit that holds this note:
  `uv sync --locked` ok; `uv run pytest` 653 passed; `uv run ruff check .` and `uv run ruff
  format --check .` clean. The 14 label-tool tests and the 24 tests of the six fixes were
  shown failing before their changes.
- 2026-12-10, Stage 4 — the review of f50d922 found no Critical and one Warning, fixed:
  the encoded-word pattern missed forms Python's email package decodes when it writes a
  name, such as an empty charset or text with spaces. It now uses that package's own
  pattern. From its notes: tests now pin the early checks in `forward` and `update_draft`
  and that quoted text counts towards the shared limit. Left as they are: a label id given
  in both lists in different case, and an encoded word in a name a forward carries.
  Checks after the fix: `uv run pytest` 661 passed, ruff clean.
- 2026-12-10, Stage 4 — the re-run on f733034 found one Warning, fixed: the wider pattern
  took seconds to search a hostile name of tens of kilobytes. A new attachment's name is
  now held to 255 characters before any check on it. A test also pins that quoted HTML
  counts towards the shared limit. Checks after the fix: `uv run pytest` 663 passed, ruff
  clean. The reviewer was not run a third time; the fix is the one it named.
