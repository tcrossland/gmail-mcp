# Backlog

Ordered top to bottom. The top item is what gets picked up next.
Tag each item — type: feat/fix/debt/chore, value: H/M/L, effort: H/M/L — and a
one-line "why now". Optional ID (BL-NN) only if you want plans or commits to
reference items. Next may group its items under a heading for the release they are
meant for ("### <version>"), earliest first, with the rest under "### Unscheduled";
the release ritual lists any item still under a version's heading when that version
is cut. Later is never grouped by release. When an item ships, move its user-facing
outcome to CHANGELOG.md (Unreleased), then delete the line here. Now names the
active plan's file, and reads "(none — no active plan)" when no plan is live.

## Now (this plan)
- (none — no active plan)

## Next

### Unscheduled
- Page through search results and drafts — feat — value: H, effort: L — `search_threads` and `list_drafts` stop at 50 with no way to continue, and `list_drafts` takes no query; the built-in Gmail connector pages both
- Keep the original's formatting in a forward — feat — value: M, effort: M — a forward shows the original as plain text, so bold, links and inline pictures are lost
- Quote the original in a reply — feat — value: M, effort: M — `reply` and a reply draft carry only the new text, so a recipient loses the context; shares the work of showing the original as HTML with the forward item above
- Read a message as headers only, or with its HTML — feat — value: M, effort: L — every read returns plain text, cut at 20,000 characters a message; a headers-only read makes a long thread cheap to scan

## Later / maybe
- Attach a new file to outgoing mail and drafts — feat — value: M, effort: M — needs a test of how claude.ai hands a file to a custom connector
- Append the mailbox's Gmail signature when sending — feat — value: L, effort: L — the send-as settings the server already reads at start-up carry the signature, with no new scope; untested whether the primary address's comes back filled
- Download attachments larger than 5 MB — feat — value: L, effort: L — the built-in connector takes 12 MB; needs a test of what claude.ai accepts from a custom connector
- Link each message and draft to its page in Gmail — feat — value: L, effort: L — lets the owner open what a result names; the built-in connector returns one

## Parked (with reason)
- Allowed-recipient list for the sending tools — feat — value: H, effort: M — a server-side check on where mail goes, noted in ADR 0006. Parked by the owner on 2026-12-10, with every tool on both connectors set to Always ask
