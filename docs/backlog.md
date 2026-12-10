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

## Later / maybe

## Parked (with reason)
- Allowed-recipient list for the sending tools — feat — value: H, effort: M — a server-side check on where mail goes, noted in ADR 0006. Parked by the owner on 2026-12-10, with every tool on both connectors set to Always ask
