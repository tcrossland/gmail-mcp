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
- [ ] Search each mailbox on or after 2026-12-17, from the mail folder — chore — value: M, effort: L — why now: confirms Personal-mode tokens outlive Google's 7-day expiry for Testing apps; deferred from the multi-account plan, now archived
- [ ] Sign in straight to Secret Manager for a mailbox used only from claude.ai — feat — value: M, effort: M — why now: Cloud Run is the main use, yet `login` stores the token in the macOS Keychain and `remote deploy` copies it out, so a remote-only mailbox needs a Mac and keeps a second copy of its token. Changes where tokens live, so it starts with an ADR
- [ ] Write tools to match the built-in connector, opt-in per mailbox in tiers (labels; Trash and Spam; send, reply and forward; draft update and delete) — feat — value: H, effort: H — why now: the built-in connector offers them for one mailbox only. Changes the invariants on tools and scopes in `CLAUDE.md`, so it starts with an ADR; labels, Trash and Spam need `gmail.modify`, and every mailbox signs in again

## Later / maybe
- (none)

## Parked (with reason)
- (none)
