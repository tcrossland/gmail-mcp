# Backlog

Ordered top to bottom. The top item is what gets picked up next.
Tag each item — type: feat/fix/debt/chore, value: H/M/L, effort: H/M/L — and a
one-line "why now". Optional ID (BL-NN) only if you want plans or commits to
reference items. Next may group its items under a heading for the release they are
meant for ("### <version>"), earliest first, with the rest under "### Unscheduled";
the release ritual lists any item still under a version's heading when that version
is cut. Later is never grouped by release. When an item ships, delete the line here.
Until a first version is released, CHANGELOG.md (Unreleased) lists only what that
release adds, a line for each capability, so an item that refines one already listed
gets no line of its own. After the first release, move each shipped item's
user-facing outcome to Unreleased. Now names the active plan's file, and reads
"(none — no active plan)" when no plan is live.

## Now (this plan)
- `docs/plans/later-items.md` — links, signatures, larger downloads and new attachments

## Next

### Unscheduled
- Add and remove labels in one call (`update_message_labels`) — feat — value: L, effort: L — no new scope under `--manage`; saves a call when moving mail between labels, and the built-in Gmail connector has it

## Later / maybe
- One limit on a reply's files and its quoted original together — fix — value: M, effort: L — each is held to 10 MB on its own, so a reply can reach about 20 MB; untested whether Gmail accepts that as one request
- Refuse a bad address, subject or reply id before fetching attachments and the signature — debt — value: L, effort: L — nothing is sent, but up to 20 files are fetched before the refusal
- Say why a forward of a message with an unreadable From fails — fix — value: L, effort: L — it reports "unexpected error", where a quoting reply to the same message says what to do
- Refuse an attachment name written as an encoded word — fix — value: L, effort: L — a mail program may decode `=?utf-8?b?…?=` to a name other than the one the result lists
- Refuse `quote_original` given with a `draft_id` — fix — value: L, effort: L — `send_message` ignores it silently, where it refuses every other field
- List the pictures a reply carried in its result — feat — value: L, effort: L — a forward's result has `inline_pictures`; a reply's has none
- One charset reader in `mime.py` — debt — value: L, effort: L — three places read a part's charset, each a little differently
- Inline pictures in new mail — feat — value: L, effort: M — new attachments go as files only; the built-in Gmail connector can show one inside the text
- Mail filters (`list_filters`, `create_filter`) — feat — value: M, effort: H — needs `gmail.settings.basic`, so an ADR, a change to the scope invariant and its own opt-in; a filter that forwards or deletes is a standing rule
- Workspace sensitivity labels — feat — value: L, effort: M — the built-in Gmail connector applies them; the scope it needs is unchecked

## Parked (with reason)
- Allowed-recipient list for the sending tools — feat — value: H, effort: M — a server-side check on where mail goes, noted in ADR 0006. Parked by the owner on 2026-12-10, with every tool on both connectors set to Always ask
