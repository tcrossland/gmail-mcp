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
- Allowed-recipient list for the sending tools — feat — value: H, effort: M — claude.ai's approval prompt is the only check on where mail goes, and a scheduled task sent unasked while the tool was on Needs approval; a server-side check is noted in ADR 0006
- Keep the original's formatting in a forward — feat — value: M, effort: M — a forward shows the original as plain text, so bold, links and inline pictures are lost

## Later / maybe
- Attach a new file to outgoing mail and drafts — feat — value: M, effort: M — needs a test of how claude.ai hands a file to a custom connector
- Append the mailbox's Gmail signature when sending — feat — value: L, effort: L — the send-as settings the server already reads at start-up carry the signature, with no new scope; untested whether the primary address's comes back filled

## Parked (with reason)
- (none)
